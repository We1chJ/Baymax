'''

'''



import sys
from pathlib import Path
from PIL import Image, ImageTk
SCREEN = (480, 320) # size of the lcd screen

def load_faces(folder):
    paths = sorted(Path(folder).glob("*.png"))
    if not paths:
        sys.exit(f"No faces PNGs found in {folder}")
    faces = []
    for path in paths:
        img = Image.open(path).convert("RGBA") # keep transparent background
        img.thumbnail(SCREEN)
        faces.append((path.stem, img))
    return faces


def compose(face, bg="black"):
    canvas = Image.new("RGB", SCREEN, bg) 
    position = ((SCREEN[0] - face.width) // 2, (SCREEN[1] - face.height) // 2) # center pos
    canvas.paste(face, position, face)
    return canvas


# test on the Mac
def run_window(faces):
    import tkinter as tk
    from PIL import ImageTk
    root = tk.Tk()
    label = tk.Label(root)
    label.pack()

    index = [0]  # Use a list to allow modification in nested function

    def show(i):
        img = compose(faces[i][1])
        photo = ImageTk.PhotoImage(img)
        label.configure(image=photo) # make sure to not delete it
        label.image = photo  # Keep a reference to avoid garbage collection

    def next_face(event):
        index[0] = (index[0] + 1) % len(faces)
        show(index[0])

    def prev_face(event):
        index[0] = (index[0] - 1) % len(faces)
        show(index[0])

    root.bind("<Right>", next_face)
    root.bind("<Left>", prev_face)

    # auto advance to next
    def auto_next():
        next_face(None)
        root.after(800, auto_next) 

    show(0)
    root.after(800, auto_next)
    root.mainloop()

if __name__ == "__main__":
    faces = load_faces("faces")
    # compose(faces[0][1]).show()
    run_window(faces)

