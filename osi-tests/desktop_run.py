"""Drive the real OsdagBridge Desktop window: open an OSI, Design, Save PDF. Writes run.json.

Usage: python desktop_run.py <file.osi> <results folder>
Set MESA_DLL to an opengl32.dll to use a software renderer (machines without a GPU).
"""
import ctypes
import faulthandler
import json
import multiprocessing
import os
import subprocess
import sys
import time
import traceback
from io import BytesIO
from pathlib import Path

DESIGN_MINUTES = 40
REPORT_MINUTES = 15
CAD_FIGURES = ("cross_section", "girder_3d", "final_geometry")


def stop_now(code):
    """End at once, with any analysis processes still running.

    os._exit can hang on Windows while a design thread is busy, and normal
    Qt/OpenGL teardown can crash after the result is already known.
    """
    for child in multiprocessing.active_children():
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(child.pid)], capture_output=True)
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.TerminateProcess.argtypes = (ctypes.c_void_p, ctypes.c_uint)
    kernel32.TerminateProcess(kernel32.GetCurrentProcess(), code)


def main():
    osi, out = (Path(p).resolve() for p in sys.argv[1:3])
    figures = out / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    pdf = out / f"{osi.stem}.pdf"
    pdf.unlink(missing_ok=True)
    pdf.with_suffix(".tex").unlink(missing_ok=True)
    # Never hang: dump every thread's stack and exit if something blocks the GUI thread.
    faulthandler.dump_traceback_later((DESIGN_MINUTES + REPORT_MINUTES + 5) * 60, exit=True)

    if os.environ.get("MESA_DLL"):
        # Loaded first and by full path, so later requests for opengl32.dll reuse it.
        ctypes.WinDLL(os.environ["MESA_DLL"], winmode=0)
        print("Software OpenGL:", os.environ["MESA_DLL"], flush=True)

    from osdagbridge_desktop.__main__ import create_sqlite, ensure_osdag_core_db
    create_sqlite()
    ensure_osdag_core_db()

    from PIL import Image
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton

    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, True)
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    from osdagbridge_core.bridge_types.plate_girder.plategirderbridge import PlateGirderBridge
    from osdagbridge_desktop.resources import resources_rc  # noqa: F401
    from osdagbridge_desktop.ui.dialogs import custom_messagebox
    from osdagbridge_desktop.ui.dialogs.report_options import ReportOptionsDialog
    from osdagbridge_desktop.ui.docks.output_dock import OutputDock
    from osdagbridge_desktop.ui.template_page import CustomWindow

    checks, messages, captured, seconds = [], [], {}, {}

    def check(name, passed, detail=""):
        checks.append({"check": name, "passed": bool(passed), "detail": str(detail)})
        print(f"{'PASS' if passed else 'FAIL'}: {name}" + (f" ({detail})" if detail else ""), flush=True)
        return bool(passed)

    # Record message boxes and press their first button, since nobody is here to click.
    box = custom_messagebox.CustomMessageBox
    box_init = box.__init__

    def init(self, title="Message", text="Message", informativeText="", buttons=("OK",), dialogType="Information"):
        box_init(self, title, text, informativeText, list(buttons), dialogType)
        self._ci = (dialogType, title, text, informativeText, list(buttons)[0])

    def answer(self):
        kind, title, text, info, button = self._ci
        messages.append({"type": kind, "title": title, "text": text, "details": info})
        print(f"[{kind} box] {title}: {text}", flush=True)
        self.deleteLater()
        return button

    box.__init__, box.exec = init, answer
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(pdf), "PDF Files (*.pdf)"))

    # Keep a copy of the figures the app hands to its own report.
    app_capture = OutputDock._capture_data

    def capture(self):
        data = app_capture(self)
        captured.update((data or {}).get("figure_data", {}))
        return data

    OutputDock._capture_data = capture

    def wait(done, minutes):
        end = time.monotonic() + minutes * 60
        while not done():
            if time.monotonic() > end:
                return False
            app.processEvents()
            time.sleep(0.02)
        return True

    def settle(seconds):
        end = time.monotonic() + seconds
        wait(lambda: time.monotonic() > end, 1)

    def screenshot(name):
        app.primaryScreen().grabWindow(0).save(str(out / f"{name}.png"))

    def run():
        window = CustomWindow("Plate Girder Bridge", PlateGirderBridge)
        window.resize(1600, 900)
        window.show()
        settle(3)
        if not window.load_osi_from_path(str(osi)):
            print("The app rejected this OSI", flush=True)
            return "rejected"
        settle(1)

        started = time.monotonic()
        window.input_dock.design_btn.click()
        if not getattr(window, "_design_running", False):
            print("The app refused to start Design", flush=True)
            return "rejected"
        finished = wait(lambda: not window._design_running, DESIGN_MINUTES)
        settle(3)
        seconds["design"] = round(time.monotonic() - started)
        screenshot("after-design")
        if not check("Design finished", finished and window.backend.design_completed,
                     f"{seconds['design']} s"):
            return "failed in Design"

        def press_save():
            dialog = app.activeModalWidget()
            if not isinstance(dialog, ReportOptionsDialog):
                QTimer.singleShot(200, press_save)
                return
            next(b for b in dialog.findChildren(QPushButton) if b.text() == "Save PDF").click()

        started = time.monotonic()
        QTimer.singleShot(200, press_save)
        window.output_dock.report_btn.click()
        thread = getattr(window, "_report_thread", None)
        reported = thread is not None and wait(
            lambda: any(m["title"].startswith("Report") for m in messages), REPORT_MINUTES)
        seconds["report"] = round(time.monotonic() - started)
        screenshot("after-export")
        check("Desktop reported a saved PDF",
              reported and messages[-1]["title"] == "Report Generated Successfully",
              f"{seconds['report']} s")

        for name, data in captured.items():
            (figures / f"{name}.png").write_bytes(data)
        for name in CAD_FIGURES:
            data = captured.get(name)
            if not data:
                check(f"CAD figure {name}", False, "not captured")
                continue
            image = Image.open(BytesIO(data)).convert("RGB")
            # The most common colour is the background; a real drawing covers a visible share.
            colours = image.getcolors(image.width * image.height)
            drawn = 1 - max(n for n, _ in colours) / (image.width * image.height)
            check(f"CAD figure {name}", len(colours) > 20 and drawn > 0.01,
                  f"{image.width}x{image.height}, {len(colours)} colours, {drawn:.0%} drawn")

        tex = pdf.with_suffix(".tex")
        check("LaTeX source (.tex) saved", tex.is_file() and tex.stat().st_size > 0, tex.name)
        if check("PDF saved", pdf.is_file() and pdf.stat().st_size > 0):
            from pypdf import PdfReader
            pages = len(PdfReader(pdf).pages)
            check("PDF is readable", pages > 0, f"{pages} pages")
        return "completed" if pdf.is_file() else "failed in Save PDF"

    try:
        outcome = run()
    except Exception:
        traceback.print_exc()
        outcome = "crashed"
        check("Desktop ran without a crash", False, traceback.format_exc().splitlines()[-1])

    (out / "run.json").write_text(json.dumps(
        {"outcome": outcome, "checks": checks, "messages": messages, "seconds": seconds}, indent=2), encoding="utf-8")
    print("OUTCOME:", outcome, flush=True)
    sys.stderr.flush()
    stop_now(0)


if __name__ == "__main__":
    main()
