#!/usr/bin/env python3
"""
CapCut-style автосубтитры — одно слово за раз.

Установка:
    pip install openai-whisper
    # FFmpeg: https://ffmpeg.org/download.html  (добавить в PATH)

Использование:
    python capcut_subtitles.py --input video.mp4
    python capcut_subtitles.py --input video.mp4 --chunk 120 --lang ru --model small
"""

import argparse
import os
import re
import subprocess
import sys
import shutil
from pathlib import Path

import warnings
warnings.filterwarnings("ignore")

# Принудительно UTF-8 для Windows консоли
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import whisper


# ── Настройки стиля субтитров ────────────────────────────────────────────────

STYLE = {
    "font_size":     50,           # размер шрифта
    "outline_size":  3,            # толщина обводки
    "bold":          True,
    "position_y":    0.82,         # высота субтитров (0.0 = верх, 1.0 = низ)
    # ASS цвета в формате &HBBGGRR (не RGB!)
    "primary_color": "&H0000FFFF", # жёлтый
    "outline_color": "&H00000000", # чёрный
}


# ── Утилиты ───────────────────────────────────────────────────────────────────

def run(cmd: list, silent=True):
    kwargs = dict(check=True)
    if silent:
        kwargs["stdout"] = subprocess.DEVNULL
        kwargs["stderr"] = subprocess.DEVNULL
    subprocess.run(cmd, **kwargs)


def get_duration(path: str) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True, check=True,
    )
    return float(r.stdout.strip())


def seconds_to_ass(t: float) -> str:
    """Секунды → формат ASS: H:MM:SS.cc"""
    h  = int(t // 3600)
    m  = int((t % 3600) // 60)
    s  = int(t % 60)
    cs = int(round((t - int(t)) * 100))
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


# ── Whisper → word-level timestamps ─────────────────────────────────────────

def transcribe_words(video_path: str, model: whisper.Whisper, language: str | None) -> list[dict]:
    """
    Возвращает список слов с временными метками:
    [{"word": "Привет", "start": 0.0, "end": 0.42}, ...]
    """
    result = model.transcribe(
        video_path,
        language=language,
        word_timestamps=True,   # ключевая опция!
        verbose=False,
    )

    words = []
    for seg in result["segments"]:
        for w in seg.get("words", []):
            word = w["word"].strip()
            if word:
                words.append({
                    "word":  word,
                    "start": w["start"],
                    "end":   w["end"],
                })
    return words


# ── Генерация .ass файла ──────────────────────────────────────────────────────

def make_ass(words: list[dict], video_path: str, ass_path: str):
    """Создать ASS-субтитры: каждое слово — отдельная строка."""

    # Получаем размер видео для позиционирования
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height",
         "-of", "csv=p=0", video_path],
        capture_output=True, text=True, check=True,
    )
    try:
        w, h = map(int, r.stdout.strip().split(","))
    except Exception:
        w, h = 1920, 1080

    pos_x = w // 2
    pos_y = int(h * STYLE["position_y"])

    bold_val = "-1" if STYLE["bold"] else "0"

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Word,Arial,{STYLE["font_size"]},{STYLE["primary_color"]},{STYLE["outline_color"]},&H00000000,{bold_val},0,0,0,100,100,0,0,1,{STYLE["outline_size"]},0,5,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    lines = []
    for w_info in words:
        start = seconds_to_ass(w_info["start"])
        end   = seconds_to_ass(w_info["end"])
        # \\pos — точное позиционирование по центру
        text  = f"{{\\pos({pos_x},{pos_y})}}{w_info['word'].upper()}"
        lines.append(f"Dialogue: 0,{start},{end},Word,,0,0,0,,{text}")

    with open(ass_path, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(lines))


# ── Конвертация в 9:16 с размытым фоном ──────────────────────────────────────

def convert_to_916(input_path: str, output_path: str):
    """
    Конвертирует видео в формат 9:16 (1080x1920):
    - оригинал по центру
    - сверху и снизу — размытая копия видео как фон
    """
    filtergraph = (
        "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,"
        "gblur=sigma=30[bg];"
        "[0:v]scale=1080:-2[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2[out]"
    )
    run([
        "ffmpeg", "-y", "-i", input_path,
        "-filter_complex", filtergraph,
        "-map", "[out]",
        "-map", "0:a?",
        "-c:v", "libx264", "-preset", "fast",
        "-c:a", "copy",
        output_path,
    ])


# ── Запекание субтитров ───────────────────────────────────────────────────────

def burn_ass(video_path: str, ass_path: str, output_path: str):
    # Экранируем путь для Windows/Mac
    ass_escaped = ass_path.replace("\\", "/")
    if sys.platform == "win32":
        ass_escaped = re.sub(r"^([A-Za-z]):/", r"\1\\:/", ass_escaped)

    run(["ffmpeg", "-y",
         "-hwaccel", "cuda",
         "-i", video_path,
         "-vf", f"ass={ass_escaped}",
         "-c:v", "h264_nvenc", "-preset", "p1", "-tune", "ll",
         "-c:a", "copy",
         output_path])


# ── Конвейерная обработка ─────────────────────────────────────────────────────
#
#  Схема:
#    Thread-A (FFmpeg CPU):  нарезка + конвертация 9:16
#    Thread-B (Whisper GPU): транскрипция
#    Thread-C (FFmpeg CPU):  запекание субтитров
#
#  Всё работает параллельно через очереди.

import threading
import queue
import time

_DONE = None  # сигнал конца очереди

def elapsed(t): return f"{time.time()-t:.1f}s"


def process(input_path: str, output_dir: str, chunk_sec: int,
            whisper_model: str, language: str | None):

    os.makedirs(output_dir, exist_ok=True)
    tmp_dir = os.path.join(output_dir, "_tmp")
    os.makedirs(tmp_dir, exist_ok=True)

    raw_q  = queue.Queue(maxsize=2)
    burn_q = queue.Queue(maxsize=2)
    errors = []

    print(f"\n── Загрузка Whisper ({whisper_model}) ──────────────")
    model = whisper.load_model(whisper_model)

    # Поток 1: нарезка + конвертация 9:16
    def producer():
        try:
            duration = get_duration(input_path)
            start, idx = 0, 1
            while start < duration:
                base     = f"chunk_{idx:03d}"
                path_916 = os.path.join(tmp_dir, f"{base}_916.mp4")

                # Нарезка + конвертация в 9:16 за ОДИН проход FFmpeg
                # Размытие через scale down→up (в 20x быстрее чем gblur)
                print(f"  ✂  Нарезка + 9:16: {base}...")
                # Декодирование через CUDA, размытие на CPU, кодирование через NVENC
                fg = (
                    "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
                    "crop=1080:1920,"
                    "gblur=sigma=30[bg];"
                    "[0:v]scale=1080:-2[fg];"
                    "[bg][fg]overlay=(W-w)/2:(H-h)/2[out]"
                )
                run(["ffmpeg", "-y",
                     "-hwaccel", "cuda",
                     "-i", input_path,
                     "-ss", str(start),
                     "-t", str(chunk_sec),
                     "-filter_complex", fg,
                     "-map", "[out]", "-map", "0:a?",
                     "-r", "30",
                     "-c:v", "h264_nvenc", "-preset", "p1", "-tune", "ll",
                     "-c:a", "aac", "-avoid_negative_ts", "1",
                     path_916])
                raw_q.put((base, path_916))
                start += chunk_sec
                idx += 1
        except Exception as e:
            errors.append(e)
        finally:
            raw_q.put(_DONE)

    # Поток 2: транскрипция Whisper (GPU)
    def transcriber():
        try:
            while True:
                item = raw_q.get()
                if item is _DONE:
                    break
                base, path_916 = item
                print(f"\n  📝 Транскрипция: {base}")
                words = transcribe_words(path_916, model, language)
                print(f"     Найдено слов: {len(words)}")
                burn_q.put((base, path_916, words))
        except Exception as e:
            errors.append(e)
        finally:
            burn_q.put(_DONE)

    # Поток 3: запекание субтитров (CPU/FFmpeg)
    def burner():
        try:
            while True:
                item = burn_q.get()
                if item is _DONE:
                    break
                base, path_916, words = item
                ass_path    = os.path.join(tmp_dir, f"{base}.ass")
                output_path = os.path.join(output_dir, f"{base}_subtitled.mp4")

                make_ass(words, path_916, ass_path)
                print(f"  🎬 Запекание: {base}...")
                burn_ass(path_916, ass_path, output_path)
                os.remove(path_916)
                print(f"  ✅ Готово: {os.path.basename(output_path)}")
        except Exception as e:
            errors.append(e)

    _total_start = time.time()
    print("\n── Запуск конвейера ─────────────────────────────────")
    t1 = threading.Thread(target=producer,    name="FFmpeg-split", daemon=True)
    t2 = threading.Thread(target=transcriber, name="Whisper-GPU",  daemon=True)
    t3 = threading.Thread(target=burner,      name="FFmpeg-burn",  daemon=True)

    t1.start(); t2.start(); t3.start()
    t1.join();  t2.join();  t3.join()

    if errors:
        for e in errors:
            print(f"❌ Ошибка: {e}")
        sys.exit(1)

    shutil.rmtree(tmp_dir)
    print(f"\n🎉 Все фрагменты готовы → {os.path.abspath(output_dir)}")
    print(f"   ⏱  Общее время: {elapsed(_total_start)}")


# ── Загрузка с YouTube ───────────────────────────────────────────────────────

def is_url(s: str) -> bool:
    return s.startswith("http://") or s.startswith("https://") or s.startswith("www.")


def download_youtube(url: str, output_dir: str) -> str:
    """Скачивает видео с YouTube через yt-dlp, возвращает путь к файлу."""
    try:
        import yt_dlp
    except ImportError:
        print("❌ yt-dlp не установлен. Запусти: pip install yt-dlp")
        sys.exit(1)

    os.makedirs(output_dir, exist_ok=True)
    out_template = os.path.join(output_dir, "%(title)s.%(ext)s")

    ydl_opts = {
        # h264 30fps — в 2x быстрее обработка чем 60fps
        "format":    "bestvideo[vcodec^=avc][fps<=30][ext=mp4]+bestaudio[ext=m4a]/bestvideo[vcodec^=avc][ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]",
        "outtmpl":   out_template,
        "merge_output_format": "mp4",
        "quiet":     False,
        "no_warnings": True,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = ydl.prepare_filename(info)
        # yt-dlp может изменить расширение после merge
        if not os.path.exists(filename):
            filename = os.path.splitext(filename)[0] + ".mp4"

    print(f"✅ Скачано: {os.path.basename(filename)}")
    return filename


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="CapCut-style субтитры: одно слово за раз"
    )
    parser.add_argument("--input",  required=True,
                        help="Путь к видео (mp4, mov, mkv...) или YouTube ссылка")
    parser.add_argument("--output", default="output",
                        help="Папка для результатов (default: output/)")
    parser.add_argument("--chunk",  type=int, default=120,
                        help="Длина фрагмента в секундах (default: 120 = 2 мин)")
    parser.add_argument("--model",  default="small",
                        choices=["tiny", "base", "small", "medium", "large"],
                        help="Whisper модель (default: small)")
    parser.add_argument("--lang",   default=None,
                        help="Язык видео: 'ru', 'en', и т.д. (auto если не указан)")
    parser.add_argument("--fontsize", type=int, default=None,
                        help="Размер шрифта субтитров (default: из STYLE)")
    args = parser.parse_args()

    input_path = args.input

    # Если передана ссылка — скачиваем
    if is_url(input_path):
        print(f"\n── Скачивание с YouTube ─────────────────────────────")
        print(f"  🔗 {input_path}")
        downloads_dir = os.path.join(args.output, "_downloads")
        input_path = download_youtube(input_path, downloads_dir)

    if not os.path.exists(input_path):
        print(f"❌ Файл не найден: {input_path}")
        sys.exit(1)

    if args.fontsize:
        STYLE["font_size"] = args.fontsize

    process(input_path, args.output, args.chunk, args.model, args.lang)


if __name__ == "__main__":
    main()