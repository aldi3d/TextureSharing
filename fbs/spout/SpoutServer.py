import logging
import time
from argparse import ArgumentParser, Namespace
from typing import Optional

import numpy as np
import SpoutGL

import gpu
from gpu_extras.presets import draw_texture_2d

from ..FrameBufferSharingServer import FrameBufferSharingServer

# OpenGL constants
GL_RGBA = 0x1908
GL_BGRA = 0x80E1


class SpoutServer(FrameBufferSharingServer):
    def __init__(self, name: str = "SpoutServer"):
        super().__init__(name)
        self.ctx: Optional[SpoutGL.SpoutSender] = None
        self.width: int = 1920
        self.height: int = 1080
        self.last_timings: dict = {}

    def setup(self):
        # setup spout
        self.ctx = SpoutGL.SpoutSender()
        self.ctx.setSenderName(self.name)

    def draw_texture(self, offscreen: gpu.types.GPUOffScreen, rect_pos: tuple[int, int], width: int, height: int):
        draw_texture_2d(offscreen.texture_color, rect_pos, width, height)

    def send_texture(self, offscreen: gpu.types.GPUOffScreen, width: int, height: int, is_flipped: bool = False):
        if not self.ctx:
            return

        texture = offscreen.texture_color
        self.width = texture.width
        self.height = texture.height

        # GPU -> CPU readback (synchronous: waits for the GPU to finish the frame)
        t0 = time.perf_counter()
        texture_data = texture.read()
        # Zero-copy view on the gpu.types.Buffer when possible
        flat_np = np.asarray(texture_data, dtype=np.uint8)
        if flat_np.strides[-1] != flat_np.itemsize:
            # Blender < 5.2 exposed transposed buffer strides (fixed in 89a0750)
            flat_np = flat_np.transpose()
        if not flat_np.flags.c_contiguous:
            flat_np = np.ascontiguousarray(flat_np)
        t1 = time.perf_counter()

        # Let Spout do the vertical flip (bInvert) instead of copying in numpy
        success = self.ctx.sendImage(flat_np, self.width, self.height, GL_RGBA, bool(is_flipped), 0)
        t2 = time.perf_counter()

        self.last_timings = {"read": (t1 - t0) * 1000.0, "send": (t2 - t1) * 1000.0}

        if not success:
            logging.warning("Could not send spout image.")
            return

        # Indicate that a frame is ready to read
        self.ctx.setFrameSync(self.name)

    def can_memory_buffer(self):
        return True

    def create_memory_buffer(self, texture_name: str, size: int):
        success = self.ctx.createMemoryBuffer(texture_name, size)

        if not success:
            logging.warning("Could not create memory buffer.")

        return

    def write_memory_buffer(self, texture_name: str, buffer):
        success = self.ctx.writeMemoryBuffer(texture_name, buffer, len(buffer))

        if not success:
            logging.warning("Could not write memory buffer.")

        return

    def release(self):
        if self.ctx:
            self.ctx.releaseSender()