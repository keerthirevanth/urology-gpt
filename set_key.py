"""Open a small window to save a Claude API key to your Windows account.

The key is shown only as dots. It is checked with Claude (free) before it is saved.
"""
import sys
import tkinter as tk
import winreg

import anthropic


def check(raw: str) -> tuple[str, str]:
    """Return (key, problem). An empty problem means the key is good."""
    key = "".join(c for c in raw if c.isprintable()).strip().strip("'\"")
    if not key:
        return "", "The box is empty. Copy your key, then click Paste."
    if not key.startswith("sk-ant-") or " " in key:
        return "", "That is not a Claude API key. It should start with sk-ant-"
    try:
        anthropic.Anthropic(api_key=key, timeout=20, max_retries=1).models.list(limit=1)
    except anthropic.AuthenticationError:
        return "", "Claude rejected this key. Copy the whole key, or create a new one."
    except anthropic.APIError as e:
        return "", f"Could not check the key ({type(e).__name__}). Check your internet and try again."
    return key, ""


def save(key: str) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "ANTHROPIC_API_KEY", 0, winreg.REG_SZ, key)


def main() -> int:
    saved = False
    root = tk.Tk()
    root.title("Urology GPT: save Claude API key")
    root.attributes("-topmost", True)
    root.resizable(False, False)
    box = tk.Frame(root, padx=22, pady=18)
    box.pack()
    font = ("Segoe UI", 11)
    tk.Label(box, text="1. Copy your key from platform.claude.com (it starts with sk-ant-)\n"
                       "2. Click Paste, then click Save", font=font, justify="left").pack(anchor="w")
    entry = tk.Entry(box, show="\u2022", width=52, font=font)
    entry.pack(pady=12)
    entry.focus()
    status = tk.Label(box, text="", font=font, wraplength=430, justify="left")

    def paste():
        try:
            text = root.clipboard_get()
        except tk.TclError:
            text = ""
        entry.delete(0, "end")
        entry.insert(0, text.strip())
        status.config(text=f"{len(entry.get())} characters pasted. Now click Save.", fg="black")

    def on_save(_event=None):
        nonlocal saved
        status.config(text="Checking with Claude...", fg="black")
        root.update()
        key, problem = check(entry.get())
        if problem:
            status.config(text="NOT SAVED. " + problem, fg="#a32020")
            return
        save(key)
        saved = True
        entry.delete(0, "end")
        status.config(text="SAVED. This window will close.", fg="#12692f")
        root.after(2500, root.destroy)

    row = tk.Frame(box)
    row.pack(anchor="w")
    tk.Button(row, text="Paste", font=font, width=10, command=paste).pack(side="left")
    tk.Button(row, text="Save", font=font, width=10, command=on_save).pack(side="left", padx=8)
    status.pack(anchor="w", pady=(12, 0))
    entry.bind("<Return>", on_save)
    root.mainloop()
    print("SAVED" if saved else "CLOSED WITHOUT SAVING")
    return 0 if saved else 1


if __name__ == "__main__":
    sys.exit(main())
