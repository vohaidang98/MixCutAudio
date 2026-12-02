"""Lõi xử lý cắt bỏ nhiều đoạn trong 1 file MP3 (giữ lại phần còn lại, nối liền không giật).

Module này KHÔNG có giao diện - chỉ chứa logic thuần, để phần giao diện (Tkinter) gọi vào.
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0


def media_tool(name):
    root = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).parent
    local = root / 'tools' / (name + '.exe')
    return str(local) if local.is_file() else shutil.which(name)


def find_file(folder, filename):
    """Quét `folder` tìm đúng file tên `filename` (không phân biệt hoa/thường).
    Báo lỗi rõ ràng nếu không thấy thư mục hoặc không thấy file."""
    root = Path(folder)
    if not root.is_dir():
        raise ValueError(f'Không tìm thấy thư mục: {folder}')
    matches = [p for p in root.iterdir() if p.is_file() and p.name.casefold() == filename.strip().casefold()]
    if not matches:
        raise ValueError(f'Không tìm thấy file "{filename}" trong thư mục {folder}. Kiểm tra lại tên/đường dẫn.')
    return matches[0]


def parse_timestamp(text):
    """Nhận "H:MM:SS", "MM:SS" hoặc số giây thuần (vd "45"), trả về số giây (float)."""
    text = text.strip()
    if not text:
        raise ValueError('Thời điểm không được để trống.')
    if re.fullmatch(r'\d+(\.\d+)?', text):
        return float(text)
    parts = text.split(':')
    if len(parts) > 3 or not all(re.fullmatch(r'\d+(\.\d+)?', p) for p in parts):
        raise ValueError(f'Thời điểm không hợp lệ: "{text}" (dùng H:MM:SS, MM:SS hoặc số giây).')
    values = [float(p) for p in parts]
    while len(values) < 3:
        values.insert(0, 0.0)
    h, m, s = values
    return h * 3600 + m * 60 + s


def probe_duration(path):
    ffprobe = media_tool('ffprobe') or 'ffprobe'
    result = subprocess.run([ffprobe, '-v', 'error', '-show_entries', 'format=duration',
                             '-of', 'default=nw=1:nk=1', str(path)],
                            capture_output=True, encoding='utf-8', errors='replace',
                             creationflags=FLAGS, timeout=30)
    try:
        value = float(result.stdout)
    except ValueError:
        raise ValueError(f'Không đọc được thời lượng file: {path.name}')
    if result.returncode or value <= 0:
        raise ValueError(f'File không hợp lệ hoặc không có âm thanh: {path.name}')
    return value


def keep_ranges(duration, cut_ranges):
    """cut_ranges: list (start, end) giây cần CẮT BỎ (có thể trùng nhau/không theo thứ tự).
    Trả về list (start, end) các đoạn CẦN GIỮ LẠI, theo đúng thứ tự thời gian gốc."""
    cuts = sorted((max(0.0, min(s, duration)), max(0.0, min(e, duration)))
                  for s, e in cut_ranges if e > s)
    merged = []
    for s, e in cuts:
        if merged and s <= merged[-1][1] + 0.001:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    keep = []
    cursor = 0.0
    for s, e in merged:
        if s > cursor + 0.001:
            keep.append((cursor, s))
        cursor = max(cursor, e)
    if cursor < duration - 0.001:
        keep.append((cursor, duration))
    return keep


def cut_segments(path, cut_ranges, output_path):
    """Cắt bỏ các đoạn trong `cut_ranges` khỏi file âm thanh tại `path`, ghi file MP3 kết quả
    vào `output_path` (nối liền các đoạn còn lại, không giật/click tại điểm nối nhờ re-encode
    qua filter atrim+concat thay vì cắt thô bằng stream copy)."""
    duration = probe_duration(path)
    keep = keep_ranges(duration, cut_ranges)
    if not keep:
        raise ValueError('Đã cắt bỏ toàn bộ bài hát, không còn đoạn nào để giữ lại.')
    ffmpeg = media_tool('ffmpeg') or 'ffmpeg'
    if len(keep) == 1 and abs(keep[0][0]) < 0.001 and abs(keep[0][1] - duration) < 0.001:
        raise ValueError('Không có đoạn hợp lệ nào bị cắt (thời điểm bắt đầu/kết thúc nằm ngoài bài hát).')
    filters, labels = [], []
    for i, (s, e) in enumerate(keep):
        filters.append(f'[0:a]atrim={s:.3f}:{e:.3f},asetpts=PTS-STARTPTS[a{i}]')
        labels.append(f'[a{i}]')
    filter_complex = ';'.join(filters) + ';' + ''.join(labels) + f'concat=n={len(keep)}:v=0:a=1[out]'
    args = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', '-i', str(path),
            '-filter_complex', filter_complex, '-map', '[out]', '-c:a', 'libmp3lame', '-q:a', '2',
            str(output_path)]
    result = subprocess.run(args, capture_output=True, encoding='utf-8', errors='replace',
                            creationflags=FLAGS, timeout=600)
    if result.returncode:
        raise RuntimeError(f'Lỗi ffmpeg khi cắt {path.name}:\n{result.stderr[-2000:]}')
    return keep
