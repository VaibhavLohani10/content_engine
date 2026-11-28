import asyncio
import os
import tempfile
import tkinter as tk
from tkinter import ttk

import edge_tts

VOICES = [
    "en-IN-NeerjaNeural", "en-IN-PrabhatNeural",
    "en-US-AriaNeural", "en-GB-SoniaNeural",
    "hi-IN-SwaraNeural", "hi-IN-MadhurNeural",
]

def speak():
    text = box.get("1.0", "end").strip()
    if not text:
        return
    out = os.path.join(tempfile.gettempdir(), "tts_test.mp3")
    rate = f"{int(speed.get()):+d}%"
    asyncio.run(edge_tts.Communicate(text, voice.get(), rate=rate).save(out))
    os.startfile(out)

root = tk.Tk()
root.title("Voice Tester")
voice = tk.StringVar(value=VOICES[0])
speed = tk.Scale(root, from_=-50, to=50, orient="horizontal", label="Speed %")
speed.set(-5)

ttk.Combobox(root, textvariable=voice, values=VOICES, width=30).pack(padx=10, pady=5)
speed.pack(fill="x", padx=10)
box = tk.Text(root, width=50, height=6)
box.pack(padx=10, pady=5)
box.insert("1.0", "Choose the correct sentence.")
ttk.Button(root, text="Speak", command=speak).pack(pady=8)
root.mainloop()