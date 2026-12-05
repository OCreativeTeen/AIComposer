#!/usr/bin/env python3
"""音效库。按分类浏览 Freesound，试听，留下的文件进 D:\\AI_MEDIA\\sounds。

运行：python GUI_sounds.py
"""
import tkinter as tk

from gui.sound_library import build_sound_library


def main() -> None:
    root = tk.Tk()
    build_sound_library(root)
    root.mainloop()


if __name__ == "__main__":
    main()
