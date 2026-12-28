"""Start UI jobs after collecting unreachable UI cycles on the main thread.

Tk variables/images may live in Python reference cycles after widgets close.
If a numerical worker triggers collection first, their finalizers call Tcl from
that worker and can block or raise. Collect these cycles before launching work.
Worker targets must capture only computation inputs, queues and cancellation
Events; never widgets, Tk variables, images or bound widget methods.
"""
import gc
from threading import Thread, current_thread, main_thread


def start_background(target, *, daemon=True):
    if current_thread() is not main_thread():
        raise RuntimeError('Start UI background jobs from the main thread.')
    gc.collect()
    thread = Thread(target=target, daemon=daemon)
    thread.start()
    return thread
