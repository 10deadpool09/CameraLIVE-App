# -*- coding: utf-8 -*-
"""
Created on Mon Oct 20 16:43:14 2025

@author: SomethingWithLasers
"""

# basler_gui_save_app.py
# Combined Tkinter app with live camera display + save-data behavior per user script.
# Adjust USER CONFIG as needed.

import os
import time
import threading
import queue
import subprocess
from datetime import datetime
import cv2
import numpy as np
from pypylon import pylon
import configparser
import pyautogui
import tkinter as tk
from tkinter import scrolledtext
from PIL import Image, ImageTk
import sys
import io


pyautogui.FAILSAFE = False

# ================= USER CONFIG (edit as required) =================
FILEPATH = r"E:\microfluidicsbackupaarya\21.01.2026_THP1_CaF2\50 nLps"   # working directory where GageStream2Disk.exe resides
NUM_IMAGES = 500000
QUEUE_MAXSIZE = 500000
WATCHDOG_INTERVAL = 2.0
DISPLAY_INTERVAL = 50   # ms
PIXEL_FORMAT = "Mono8"
EXPOSURE_TIME = 100        # µs
FPS_TARGET = 1040.0
IMAGE_WIDTH = 320
IMAGE_HEIGHT = 496
OFFSET_X = 0
OFFSET_Y = 0
SAVE_FORMAT = ".npy"      # ".npy", ".tiff", ".png", ".raw", ".bmp", ".jpg"
SAVE_DIR_BASE = "IMAGES"
FOLDER_NAME = "CAPTURE"
FILE_NAME_PREFIX = "frame"
SHOW_WARNINGS = True
DAQ_EXE = "GageStream2Disk.exe"   # your DAQ executable name
DAQ_INI = "Stream2Disk.ini"
BASE_FILENAME_DATA = "Trigger data_10000_96 sec.dat"
SAVE_TRIGGER = False

# =================================================================

if not os.path.exists(FILEPATH):
    try:
        os.makedirs(FILEPATH)
        print(f"[INFO] Created directory: {FILEPATH}")
    except Exception as e:
        print(f"[ERROR] Could not create directory {FILEPATH}: {e}")


# change working dir
try:
    os.chdir(FILEPATH)
    print(f"[INFO] Working directory set to: {FILEPATH}")
except Exception as e:
    print(f"[WARN] Could not set working directory to {FILEPATH}: {e}")


# #text control frame
# params = tk.Tk()
# params.title("Parameter control board")

# def change_FPS(event=None):
#     try:
#         text = text_entry.get()
#         global NUM_IMAGES,FPS_TARGET
#         seconds = int(text)
#         NUM_IMAGES = seconds*int(FPS_TARGET)
        
#     except tk.TclError:
#         return
    
# text_entry_frame = tk.Frame()
# text_entry_frame.pack(pady = 10)
# tk.Label(text_entry_frame, text = "Seconds? (Press Enter)").pack(side=tk.LEFT)

# text_entry = tk.Entry(text_entry_frame)
# text_entry.pack(side=tk.LEFT, padx=5)
# text_entry.bind("<Return>", change_FPS)
# text_entry.insert(0, "100")


# -------- Redirect stdout to Tkinter Text widget --------
class TextRedirector(io.StringIO):
    """Redirects print() output to a Tkinter Text widget and keeps a copy."""
    def __init__(self, text_widget):
        super().__init__()
        self.text_widget = text_widget
        self.copied_text = ""

    def write(self, s):
        self.text_widget.insert("end", s)
        self.text_widget.see("end")
        self.text_widget.update_idletasks()
        self.copied_text += s  # keep a local copy too

    def flush(self):
        pass

    def get_text(self):
        return self.copied_text

        
# Helper: unique filename generator
def get_unique_filename(filename):
    if not os.path.exists(filename):
        return filename
    name, ext = os.path.splitext(filename)
    counter = 1
    new_filename = f"{name}_{counter}{ext}"
    while os.path.exists(new_filename):
        counter += 1
        new_filename = f"{name}_{counter}{ext}"
    return new_filename

OUTPUT_FILENAME_DATA = get_unique_filename(BASE_FILENAME_DATA)

if SAVE_TRIGGER:
    Stream2Disk = configparser.ConfigParser()


# Create Stream2Disk.ini (same content as provided)
ini_text = """[Acquisition]
Mode = Single
SampleRate = 100000000
Depth = -1
SegmentSize = -1
SegmentCount = 1
TriggerHoldOff = 0
TriggerDelay = 0
TriggerTimeOut = 0
ExtClk = 0

[Channel1]
Range = 10000
Coupling = DC
Impedance = 50

[Channel2]
Range = 10000
Coupling = DC
Impedance = 50

[Channel3]
Range = 10000
Coupling = DC
Impedance = 50

[Channel4]
Range = 10000
Coupling =DC
Impedance = 50

[Trigger1]
Condition = Rising
Level = 0
Source = 0

[StmConfig]
; Save streaming data into a file 
; 1=Save, 0=Discard
SaveToFile = 1
; WINDOWS file flag
; Depending on the CPU chipset, the speed of saving to disk can be optimized with this flag
FileFlagNoBuffering = 0
; Behavior of the program when the FIFO overflow error is detected
; =1: Stop the program rigth away
; =0: Transfer all valid data remain in memory then stop
ErrorHandlingMode = 1
;Timeout data transfer in milliseconds
TimeoutOnTransfer = 500000
;Stream Buffer Size in bytes
BufferSize = 8388608
; The name of the file to save data. The extension .dat will be added to the file name
DataFile = output
;Data Packing mode - Only available on CompuScope EON Expresss
; 0 = Unpack, 1 = Packed_8, 2 = Packed_12
DataPackMode = 0"""

if SAVE_TRIGGER:
    with open(DAQ_INI, "w") as f:
        f.write(ini_text)

    
def enable_trigger_output(camera):
    """Enable Line3 as ExposureActive output (during saving)."""
    try:
        camera.LineSelector.SetValue("Line3")
        camera.LineMode.SetValue("Output")
        camera.LineSource.SetValue("ExposureActive")
        print("[INFO] Line3 trigger output ENABLED.")
    except Exception:
        print("[WARN] Could not enable Line3 trigger output.")


def disable_trigger_output(camera):
    """Turn off Line3 output."""
    try:
        camera.LineSelector.SetValue("Line3")
        camera.LineMode.SetValue("Input")
        camera.LineSource.SetValue("Off")
        print("[INFO] Line3 trigger output DISABLED.")
    except Exception:
        print("[WARN] Could not disable Line3 trigger output.")
        pass


# ============================================================================
# Camera initialization (opened lazily when Start Camera is pressed)
# We'll create camera object but open on Start; keep config function to reuse settings.
# ============================================================================
def configure_camera(camera):
    """Configure camera with user settings. Assumes camera.Open() already called."""
    camera.AcquisitionMode.SetValue("Continuous")
    camera.TriggerMode.SetValue("Off")
    camera.ExposureAuto.SetValue("Off")
    camera.ExposureMode.SetValue('Timed')
    camera.SensorReadoutMode.SetValue("Fast")
    
    try:
        camera.PixelFormat.SetValue(PIXEL_FORMAT)
    except Exception:
        print(f"[WARN] Could not set pixel format to {PIXEL_FORMAT}")
    # try older/newer node names for buffer handling
    try:
        camera.StreamBufferHandlingMode.SetValue("OldestFirst")
    except Exception:
        try:
            camera.BufferHandlingMode.SetValue("OldestFirst")
        except Exception:
            pass
    try:
        camera.DeviceLinkThroughputLimitMode.SetValue("Off")
    except Exception:
        pass
    try:
        camera.AcquisitionFrameRateEnable.SetValue(True)
        camera.AcquisitionFrameRate.SetValue(FPS_TARGET)
    except Exception:
        pass
    camera.ExposureAuto.SetValue("Off")
    try:
        camera.ExposureTime.SetValue(EXPOSURE_TIME)
    except Exception:
        print("[WARN] Could not set ExposureTime")
    # ROI
    max_w, max_h = camera.Width.Max, camera.Height.Max
    image_width = min(IMAGE_WIDTH, max_w)
    image_height = min(IMAGE_HEIGHT, max_h)
    try:
        camera.Width.SetValue(image_width)
        camera.Height.SetValue(image_height)
        camera.OffsetX.SetValue(OFFSET_X)
        camera.OffsetY.SetValue(OFFSET_Y)
    except Exception as e:
        print(f"[WARN] Could not set ROI: {e}")
    print(f"[INFO] ROI: {image_width}x{image_height}")

    disable_trigger_output(camera)

    try:
        camera.MaxNumBuffer = 1000
    except Exception:
        pass

# ============================================================================

class BaslerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Basler Capture App")
        self.root.geometry("1000x800")

        # GUI frames
        self.image_label = tk.Label(root, bg="white")
        self.image_label.pack(expand=True, fill="both")

        controls = tk.Frame(root)
        controls.pack(fill="x", pady=6)
        
        # Console area
        self.console_box = scrolledtext.ScrolledText(root, height=10, bg="#111", fg="#0f0", insertbackground="white")
        self.console_box.pack(fill="x", padx=10, pady=5)

        # Redirect print() output to console_box
        sys.stdout = TextRedirector(self.console_box)

        self.start_btn = tk.Button(controls, text="Start Camera", command=self.start_camera)
        self.start_btn.pack(side="left", padx=6)
        self.stop_btn = tk.Button(controls, text="Stop Camera", command=self.stop_camera)
        self.stop_btn.pack(side="left", padx=6)
        self.save_btn = tk.Button(controls, text="Save Data", command=self.start_save_sequence)
        self.save_btn.pack(side="left", padx=6)
        self.quit_btn = tk.Button(controls, text="Quit", command=self.quit_app)
        self.quit_btn.pack(side="left", padx=6)
        
        self.seconds = tk.Entry(controls)
        self.seconds.pack(side="right",padx=6)
        self.seconds.bind("<Return>",self.change_numFrames)
        self.seconds.insert(0,"10")
        self.label = tk.Label(controls,text = "Save for seconds? (press enter)")
        self.label.pack(side="right",padx=6)
        

    
        # Info label
        self.info_var = tk.StringVar(value="Status: Idle")
        self.info_label = tk.Label(root, textvariable=self.info_var)
        self.info_label.pack(fill="x")

        # Camera and converter
        self.camera = None
        self.converter = None

        # Background grabbing state
        self.grab_thread = None
        self.grab_running = False
        self.frame_lock = threading.Lock()
        self.latest_frame = None   # BGR image from camera
        self.latest_block_id = None

        # Saving state
        self.saving_active = False
        self.save_threads = []  # saver & watchdog threads
        self.frame_queue = None
        self.stop_event = None
        self.frames_captured = 0
        self.frame_counter_lock = threading.Lock()
        self.save_start_time = None
        self.daq_process = None
        self.save_dir = None
        self.output_data_filename = OUTPUT_FILENAME_DATA

        # Display update loop
        self.display_interval_ms = DISPLAY_INTERVAL  # ms default refresh
        self.root.after(self.display_interval_ms, self.update_display)
        
    
    #set number of seconds to be saved
    def change_numFrames(self,event=None):
        try:
            global NUM_IMAGES,FPS_TARGET
            sec = self.seconds.get()
            sec = int(sec)
            NUM_IMAGES = sec*int(FPS_TARGET)
            
        except tk.TclError:
            return
            
        

        

        
        

    # ---------------- Camera start/stop ----------------
    def start_camera(self):
        if self.grab_running:
            print("[INFO] Camera already running.")
            return
        try:
            # instantiate camera and open
            self.camera = pylon.InstantCamera(pylon.TlFactory.GetInstance().CreateFirstDevice())
            self.camera.Open()
            configure_camera(self.camera)
            # converter
            self.converter = pylon.ImageFormatConverter()
            # if PIXEL_FORMAT has 12/10 bits, convert to Mono16, else Mono8.
            if "12" in PIXEL_FORMAT or "10" in PIXEL_FORMAT:
                self.converter.OutputPixelFormat = pylon.PixelType_Mono16
            else:
                self.converter.OutputPixelFormat = pylon.PixelType_Mono8
            self.converter.OutputBitAlignment = pylon.OutputBitAlignment_MsbAligned

            # Start grabbing with latest-image strategy (low latency)
            self.camera.StartGrabbing(pylon.GrabStrategy_OneByOne)
            self.grab_running = True
            self.grab_thread = threading.Thread(target=self.camera_grab_loop, daemon=True)
            self.grab_thread.start()
            disable_trigger_output(self.camera)

            self.info_var.set("Status: Camera running")
            print("[INFO] Camera started and grabbing in background.")
        except Exception as e:
            print(f"[ERROR] Failed to start camera: {e}")
            self.info_var.set(f"Status: Error starting camera: {e}")

    def stop_camera(self):
        if not self.grab_running:
            print("[INFO] Camera not running.")
            return
        self.grab_running = False
        try:
            if self.camera and self.camera.IsOpen():
                if self.camera.IsGrabbing():
                    self.camera.StopGrabbing()
                self.camera.Close()
            print("[INFO] Camera stopped.")
            self.info_var.set("Status: Camera stopped")
        except Exception as e:
            print(f"[WARN] Error stopping camera: {e}")

    def camera_grab_loop(self):
        """Continuously grab frames as fast as possible and store latest_frame.
           If saving_active, also enqueue frames to saving queue (blocking put)."""
        print("[INFO] Camera grab thread started.")
        while self.grab_running and self.camera.IsGrabbing():
            try:
                grabResult = self.camera.RetrieveResult(5000, pylon.TimeoutHandling_Return)
            except Exception as e:
                print(f"[WARN] RetrieveResult exception: {e}")
                continue

            if not grabResult:
                continue
            if grabResult.GrabSucceeded():
                # convert image
                
                frame_copy = self.converter.Convert(grabResult).GetArray().copy() # make a copy instead to make sure new Ram memory is not allocated at every step.
                # grabResult.Release()
                
                # try:
                #     frame = self.converter.Convert(grabResult).GetArray()
                    
                # except Exception as e:
                #     # fallback: try to get raw array
                #     try:
                #         frame = grabResult.Array
                #     except Exception:
                #         frame = None
                #         print(f"[WARN] Could not convert frame: {e}")

                # block_id = None
                # try:
                #     block_id = grabResult.BlockID
                # except Exception:
                #     block_id = None

                # update latest frame for display
                if frame_copy is not None:
                    with self.frame_lock:
                        self.latest_frame = frame_copy.copy()
                        
                        # self.latest_block_id = block_id

                    # if saving active, enqueue this frame
                    if self.saving_active:
                        # blocking put to ensure no silent drop (will wait until saver removes items)
                        # capture index assignment
                        with self.frame_counter_lock:
                            idx = self.frames_captured
                            self.frames_captured += 1
                        # put (idx, frame copy, block_id)
                        # Ensure filename numbering matches idx
                        try:
                            # If queue is full, put() will block until space frees — guaranteeing no drop
                            self.frame_queue.put((idx, frame_copy))
                        except Exception as e:
                            print(f"[WARN] Failed to enqueue frame {idx}: {e}")

                        # If we've enqueued enough frames, stop saving_active and begin post-save shutdown tasks in saver watchdog
                        if self.frames_captured >= NUM_IMAGES:
                            # mark saving as finished; saver/watcher will handle DAQ termination and rename
                            self.saving_active = False
                            disable_trigger_output(self.camera)
                            print("[INFO] Reached target number of frames for save sequence.")
                    # else:
                        # del(frame)
                        # grabResult.Release()
                        
                # release
            grabResult.Release()
        print("[INFO] Camera grab thread exiting.")

    # ---------------- Display loop ----------------
    def update_display(self):
        """Update GUI image from latest_frame every display_interval_ms."""
        frame = None
        with self.frame_lock:
            if self.latest_frame is not None:
                frame = self.latest_frame.copy()

        if frame is not None:
            # if converter set to BGR8packed, we already have BGR; otherwise if Mono, convert to RGB
            try:
                # choose display conversion based on frame shape/dtype
                if frame.ndim == 2:  # mono
                    img_rgb = cv2.cvtColor(frame, cv2.COLOR_GRAY2RGB)
                elif frame.shape[2] == 3:
                    # assume BGR -> convert to RGB for PIL
                    img_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                else:
                    img_rgb = frame
                im_pil = Image.fromarray(img_rgb)
                # resize to fit label while preserving aspect
                im_pil.thumbnail((self.image_label.winfo_width() or 800, self.image_label.winfo_height() or 600), Image.LANCZOS)
                imgtk = ImageTk.PhotoImage(im_pil)
                self.image_label.imgtk = imgtk
                self.image_label.configure(image=imgtk)
            except Exception as e:
                # fallback: skip display this cycle
                print(f"[WARN] Display update failed: {e}")

        # schedule next
        self.root.after(self.display_interval_ms, self.update_display)

    # ---------------- Save sequence ----------------
    def start_save_sequence(self):
        """Begins the save sequence: create folder, start saver and watchdog, start DAQ exe, and enable saving flag.
           This returns immediately; actual capture happens in camera grab thread which will enqueue frames.
        """
        if self.saving_active:
            print("[INFO] Save sequence already running.")
            return
        if not self.grab_running:
            print("[ERROR] Camera must be running to start save sequence.")
            return

        # prepare directories and counters
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.save_dir = os.path.join(SAVE_DIR_BASE, f"{FOLDER_NAME}_{timestamp}")
        os.makedirs(self.save_dir, exist_ok=True)
        print(f"[INFO] Saving {NUM_IMAGES} images to: {self.save_dir}")

        # unique output data filename
        self.output_data_filename = get_unique_filename(BASE_FILENAME_DATA)


        # start DAQ exe
        if SAVE_TRIGGER:
            exe_path = os.path.join(os.getcwd(), DAQ_EXE)
                    
            if not os.path.exists(exe_path):
                print(f"[ERROR] DAQ executable not found at {exe_path}. Save sequence aborted.")
                # signal saver to stop
                self.stop_event.set()
                self.saving_active = False
                return
    
            try:
                self.daq_process = subprocess.Popen([exe_path])
                print(f"[INFO] Started DAQ process: {exe_path} (PID {self.daq_process.pid})")
                time.sleep(4)
                # short delay to ensure DAQ starts
                
            except Exception as e:
                print(f"[ERROR] Failed to start DAQ process: {e}")
                self.stop_event.set()
                self.saving_active = False
                return
                
        
        
        

        
        # prepare frame queue and control flags
        self.frame_queue = queue.Queue(maxsize=QUEUE_MAXSIZE)
        self.stop_event = threading.Event()
        self.frames_captured = 0
        self.saving_active = True
        
        if SAVE_TRIGGER:
            enable_trigger_output(self.camera)
            
        self.save_start_time = time.time()
        
        # start saver and watchdog threads
        t_saver = threading.Thread(target=self.saver_thread, daemon=True)
        t_watchdog = threading.Thread(target=self.watchdog_thread, daemon=True)
        self.save_threads = [t_saver, t_watchdog]
        
       
        t_saver.start()
        t_watchdog.start()
        

        # Update info label
        self.info_var.set("Status: Saving data...")

        # Note: actual enqueuing of frames happens inside camera_grab_loop
        # Wait for saver threads to finish in background; caller does not block GUI.

        # Also create Stream2Disk.ini already written at startup; if needed, pass args to exe

        print("[INFO] Save sequence started.")

    def saver_thread(self):
        """Consumes from frame_queue and writes to disk in appropriate format. On completion it stops DAQ and renames output file."""
        print("[INFO] Saver thread started.")
        saved_count = 0
        
        
        try:
            while (not self.stop_event.is_set()) or (not self.frame_queue.empty()):
                try:
                    idx, frame = self.frame_queue.get(timeout=0.2)
                except queue.Empty:
                    # if saving is finished and queue empty, exit
                    if not self.saving_active and self.frame_queue.empty():
                        break
                    continue

                # build filename and save according to SAVE_FORMAT
                try:
                    if SAVE_FORMAT.lower() in [".png", ".tiff", ".tif", ".bmp", ".jpg"]:
                        filename = os.path.join(self.save_dir, f"{FILE_NAME_PREFIX}_{idx:06d}{SAVE_FORMAT}")
                        # for tiff/png, we can save as 16-bit if needed by converting dtype
                        cv2.imwrite(filename, frame)
                    elif SAVE_FORMAT.lower() == ".npy":
                        filename = os.path.join(self.save_dir, f"{FILE_NAME_PREFIX}_{idx:06d}.npy")
                        np.save(filename, frame)
                    elif SAVE_FORMAT.lower() == ".raw":
                        filename = os.path.join(self.save_dir, f"{FILE_NAME_PREFIX}_{idx:06d}.raw")
                        frame.tofile(filename)
                    else:
                        # fallback to npy
                        print(f"[WARN] Unsupported save format '{SAVE_FORMAT}', saving as .npy")
                        filename = os.path.join(self.save_dir, f"{FILE_NAME_PREFIX}_{idx:06d}.npy")
                        np.save(filename, frame)
                except Exception as e:
                    print(f"[ERROR] Failed to save frame {idx}: {e}")

                self.frame_queue.task_done()
                saved_count += 1

            disable_trigger_output(self.camera)
            print(f"[INFO] Saver thread finishing: saved {saved_count} files.")
        finally:
            
            if SAVE_TRIGGER:
                time.sleep(1)
                try:
                    # press ESC key to stop DAQ app gracefully 
                    try:
                        
                        pyautogui.press('esc')
                       
                    except Exception:
                        pass
                    if self.daq_process:
                        try:
                            self.daq_process.terminate()
                            print("[INFO] DAQ process terminated.")
                        except Exception as e:
                            print(f"[WARN] Could not terminate DAQ process: {e}")
                    # rename output file if exists (oldname "output_1.dat")
                
            
            
                   
                except Exception as e:
                    print(f"[WARN] Cleaner in saver thread encountered error: {e}")
    
                # mark saving complete
                self.stop_event.set()
                self.saving_active = False
                self.info_var.set("Status: Save complete")
                print("[INFO] Saver thread exited.")
                
                time.sleep(2)
                
                oldname = "output_1.dat"
                if os.path.exists(oldname):
                    try:
                        os.rename(oldname, self.output_data_filename)
                        print(f"[INFO] Renamed DAQ output {oldname} -> {self.output_data_filename}")
                    except Exception as e:
                        print(f"[WARN] Could not rename DAQ output file: {e}")
                
            else:
                # mark saving complete
                self.stop_event.set()
                self.saving_active = False
                self.info_var.set("Status: Save complete")
                print("[INFO] Saver thread exited.")
                
                
                    

    def watchdog_thread(self):
        """Periodic reporting of queue usage and live FPS computed from frames captured count."""
        print("[INFO] Watchdog thread started.")
        last_time = time.time()
        last_count = 0
        while not (self.stop_event.is_set() and self.frame_queue.empty()):
            time.sleep(WATCHDOG_INTERVAL)
            with self.frame_counter_lock:
                current_count = self.frames_captured
            now = time.time()
            dt = now - last_time
            df = current_count - last_count
            live_fps = df / dt if dt > 0 else 0.0
            last_time = now
            last_count = current_count
            used = 0
            maxq = QUEUE_MAXSIZE
            if self.frame_queue is not None:
                used = self.frame_queue.qsize()
                maxq = self.frame_queue.maxsize
            perc = 100.0 * used / maxq if maxq > 0 else 0.0
            print(f"[WATCHDOG] Progress: {current_count}/{NUM_IMAGES}  Queue: {used}/{maxq} ({perc:.1f}%)  Live FPS: {live_fps:.1f}")
            if SHOW_WARNINGS and perc > 80:
                print("[WARNING] Queue >80% full – disk may be lagging.")
            # exit condition: if frames done and queue drained
            if (not self.saving_active) and (self.frame_queue is not None) and self.frame_queue.empty():
                break

        print("[INFO] Watchdog thread exiting.")

    # ---------------- Quit ----------------
    def quit_app(self):
        # ensure background threads stopped
        print("[INFO] Quitting app...")
        # stop saving
        if self.saving_active:
            print("[INFO] Stopping save sequence...")
            self.saving_active = False
            if self.stop_event:
                self.stop_event.set()
        # stop camera
        if self.grab_running:
            self.grab_running = False
            try:
                if self.camera and self.camera.IsGrabbing():
                    self.camera.StopGrabbing()
                if self.camera and self.camera.IsOpen():
                    self.camera.Close()
            except Exception:
                pass
        # wait little bit
        time.sleep(0.5)
        self.root.quit()
        self.root.destroy()
        # params.quit()
        # params.destroy()
        
# ----------------- Run the GUI -----------------
if __name__ == "__main__":
    root = tk.Tk()
    app = BaslerApp(root)
    root.mainloop()
