"""Run independent MP3 jobs and publish only complete, newly named outputs."""

import math
import os
import subprocess
import tempfile
from dataclasses import dataclass
from itertools import count
from pathlib import Path

from cutter import cut_segments, find_file, parse_timestamp


@dataclass(frozen=True)
class Job:
    folder: str
    filename: str
    segments: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class JobEvent:
    index: int
    state: str
    message: str = ""
    output: Path | None = None


def read_ranges(segments):
    if not segments:
        raise ValueError("Thêm ít nhất một đoạn cần cắt bỏ.")
    ranges = []
    for number, (start_text, end_text) in enumerate(segments, 1):
        try:
            start = parse_timestamp(start_text)
            end = parse_timestamp(end_text)
            if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
                raise ValueError("Thời điểm kết thúc phải lớn hơn thời điểm bắt đầu.")
        except ValueError as error:
            raise ValueError(f"Đoạn {number} — {error}") from error
        ranges.append((start, end))
    return ranges


def publish_new_mp3(staged, folder, source):
    """An existing destination is never replaced, including on concurrent runs."""
    for number in count(1):
        filename = source.name if number == 1 else f"{source.stem} ({number}){source.suffix}"
        destination = folder / filename
        try:
            if os.name == "nt":
                os.rename(staged, destination)
            else:
                os.link(staged, destination)
        except FileExistsError:
            continue
        return destination


def run_job(job):
    folder_text = job.folder.strip()
    filename = job.filename.strip()
    if not folder_text:
        raise ValueError("Nhập hoặc chọn thư mục chứa MP3.")
    if not filename:
        raise ValueError("Nhập tên file MP3.")
    if Path(filename).name != filename or Path(filename).suffix.lower() != ".mp3":
        raise ValueError("Nhập tên file có đuôi .mp3 vào ô tên file.")

    source = find_file(folder_text, filename)
    ranges = read_ranges(job.segments)

    source_folder = source.parent.resolve()
    output_folder = source_folder / "MixCut-output"
    output_folder.mkdir(exist_ok=True)
    if output_folder.resolve() != output_folder:
        raise ValueError("Thư mục MixCut-output đang chuyển hướng. Hãy kiểm tra lại thư mục này.")

    # cutter.py supplies FFmpeg's -y flag. Give it only a new, private staging path.
    with tempfile.TemporaryDirectory(prefix=".mixcut-", dir=output_folder) as staging:
        staged = Path(staging) / "result.mp3"
        try:
            cut_segments(source, ranges, staged)
        except FileNotFoundError as error:
            raise ValueError("Không mở được FFmpeg/FFprobe. Kiểm tra thư mục tools hoặc PATH.") from error
        except subprocess.TimeoutExpired as error:
            raise ValueError("FFmpeg/FFprobe đã quá thời gian xử lý file.") from error
        if not staged.is_file() or not staged.stat().st_size:
            raise RuntimeError("FFmpeg chưa tạo được file MP3 kết quả.")
        return publish_new_mp3(staged, output_folder, source)


def run_batch(jobs, emit):
    for index, job in enumerate(jobs):
        emit(JobEvent(index, "running"))
        try:
            output = run_job(job)
        except Exception as error:
            emit(JobEvent(index, "error", str(error) or type(error).__name__))
        else:
            emit(JobEvent(index, "success", output=output))
    emit(JobEvent(len(jobs), "done"))
