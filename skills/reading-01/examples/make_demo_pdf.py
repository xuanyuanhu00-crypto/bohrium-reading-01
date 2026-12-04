"""Create a tiny synthetic research PDF using only the Python standard library."""
from pathlib import Path
import sys


def escape(text):
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def text(font, size, x, y, value):
    return f"BT /{font} {size} Tf {x} {y} Td ({escape(value)}) Tj ET\n"


def build(path):
    content = "".join([
        text("F2", 18, 72, 710, "Synthetic Research Paper"),
        text("F2", 14, 72, 670, "1 Introduction"),
        text("F1", 10, 72, 640, "Method A was applied to Sample A at 25 C."),
        text("F1", 10, 72, 620, "Sample A reached 42.6 MPa at 28 d."),
        text("F2", 10, 72, 570, "Table 1. Strength results"),
        text("F1", 10, 80, 520, "Mix"), text("F1", 10, 185, 520, "28 d"),
        text("F1", 10, 80, 490, "CS3"), text("F1", 10, 185, 490, "42.6"),
        text("F1", 10, 80, 460, "CS4"), text("F1", 10, 185, 460, "45.0"),
        "72 450 240 90 re S\n72 480 m 312 480 l S\n72 510 m 312 510 l S\n"
        "172 450 m 172 540 l S\n",
    ]).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
        b"<< /Length " + str(len(content)).encode("ascii") + b" >>\nstream\n" + content + b"endstream",
    ]
    payload = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(payload))
        payload.extend(f"{index} 0 obj\n".encode("ascii"))
        payload.extend(obj)
        payload.extend(b"\nendobj\n")
    xref = len(payload)
    payload.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    payload.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        payload.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    payload.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    print(f"Wrote synthetic PDF: {path}")


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd() / "demo-paper.pdf"
    build(target)
