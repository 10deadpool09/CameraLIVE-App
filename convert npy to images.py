# -*- coding: utf-8 -*-
"""
Created on Mon Oct 20 14:08:42 2025

@author: maintenance
"""

import os
import time
import threading
import numpy as np
import cv2
from PIL import Image
from collections import deque

# ========== USER CONFIG ==========
ROOT_DIR = r"E:\microfluidicsbackupaarya\17.01.2026_THP1_CaF2\50 nLps\IMAGES\CAPTURE_20260117_170645_test 2"
OUTPUT_FORMAT = ".tiff"
USE_PIL = False               # True -> use Pillow, False -> use OpenCV
DELETE_AFTER_CONVERT = False  # True -> delete .npy after successful conversion
SPEED_UPDATE_INTERVAL = 1.0   # Seconds between speed updates
OUTPUT_DIR = r"E:\microfluidicsbackupaarya\17.01.2026_THP1_CaF2\50 nLps\IMAGES\CAPTURE_20260117_170645_test 2_tiff"

# =================================

convert_count = 0
start_time = time.time()
lock = threading.Lock()
stop_event = threading.Event()
speed_history = deque(maxlen=5)  # moving average window

def convert_npy_to_image(npy_path, fmt, use_pil=False, delete_after=False):
    """Convert a single .npy file to an image and optionally delete it."""
    global convert_count
    try:
        arr = np.load(npy_path)

        # Ensure dtype is supported
        if arr.dtype not in [np.uint8, np.uint16]:
            arr = cv2.normalize(arr, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)

        # Output path = same name, new extension
        base_name = os.path.splitext(os.path.basename(npy_path))[0]
        out_path = os.path.join(OUTPUT_DIR, base_name + fmt)

        if use_pil:
            Image.fromarray(arr).save(out_path)
        else:
            success = cv2.imwrite(out_path, arr)
            if not success:
                raise IOError(f"Failed to write image: {out_path}")


        with lock:
            convert_count += 1

        if delete_after:
            os.remove(npy_path)

    except Exception as e:
        print(f"[ERROR] {npy_path}: {e}")

def speed_monitor(total_files):
    """Live speed monitor prints conversion rate and ETA."""
    global convert_count
    last_count = 0
    last_time = time.time()

    while not stop_event.is_set():
        time.sleep(SPEED_UPDATE_INTERVAL)
        with lock:
            current_count = convert_count
        now = time.time()
        dt = now - last_time
        df = current_count - last_count
        last_time = now
        last_count = current_count

        if dt > 0:
            fps = df / dt
            speed_history.append(fps)
            avg_fps = sum(speed_history) / len(speed_history)
            remaining = total_files - current_count
            eta = remaining / avg_fps if avg_fps > 0 else 0
            print(f"[SPEED] {current_count}/{total_files} converted | "
                  f"{avg_fps:.2f} files/sec | ETA: {eta/60:.1f} min", end='\r', flush=True)

def main():
    # Gather .npy files recursively
    npy_files = [os.path.join(dp, f)
                 for dp, _, files in os.walk(ROOT_DIR)
                 for f in files if f.endswith(".npy")]
    npy_files = npy_files [156000:260000]
    total = len(npy_files)
    if total == 0:
        print(f"[INFO] No .npy files found in {ROOT_DIR}")
        return

    print(f"[INFO] Found {total} .npy files under '{ROOT_DIR}'")
    print("[INFO] Starting conversion...")

    # Start speed monitor thread
    t_speed = threading.Thread(target=speed_monitor, args=(total,), daemon=True)
    t_speed.start()

    # Convert files sequentially (could also parallelize)
    for path in npy_files:
        convert_npy_to_image(path, OUTPUT_FORMAT, USE_PIL, DELETE_AFTER_CONVERT)

    # Stop monitor and report summary
    stop_event.set()
    end_time = time.time()
    duration = end_time - start_time
    avg_speed = convert_count / duration if duration > 0 else 0

    print("\n========== SUMMARY ==========")
    print(f"Total converted: {convert_count}/{total}")
    print(f"Total time: {duration:.2f} s")
    print(f"Average speed: {avg_speed:.2f} files/sec")
    print("================================")

if __name__ == "__main__":
    main()