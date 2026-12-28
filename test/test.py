"""python3 test/test.py   (the redraw tests need macOS with swift; they are skipped elsewhere)"""
import os, shutil, subprocess, sys, tempfile, unittest, zlib
H = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(H))
import pdf_missing_cjk as m

def pdf(font, extra="", page="", packed=False):
    objs = {1: "<</Type/Catalog/Pages 2 0 R>>", 2: "<</Type/Pages/Kids[3 0 R]/Count 1/Resources<</Font<</F1 5 0 R>>>>>>",
            3: f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]/Contents 4 0 R{page}>>", 5: font}
    for i, x in enumerate(extra.split("||")) if extra else []: objs[10+i] = x
    c = b"BT /F1 24 Tf 20 100 Td <65E5672C8A9E> Tj ET"
    out = b"%%PDF-1.5\n4 0 obj\n<</Length %d>>\nstream\n" % len(c) + c + b"\nendstream\nendobj\n"
    if packed:
        head, body = "", ""
        for n, o in objs.items(): head += f"{n} {len(body)} "; body += o + " "
        z = zlib.compress((head+body).encode()); out += f"20 0 obj\n<</Type/ObjStm/N {len(objs)}/First {len(head)}/Filter/FlateDecode/Length {len(z)}>>\nstream\n".encode() + z + b"\nendstream\nendobj\n"
    else: out += b"".join(f"{n} 0 obj\n{o}\nendobj\n".encode() for n, o in objs.items())
    return out + b"trailer <</Root 1 0 R>>\n%%EOF\n"

CID = "<</Type/Font/Subtype/Type0/BaseFont/%s/Encoding/UniJIS-UCS2-H/DescendantFonts[<</Type/Font/Subtype/CIDFontType2/BaseFont/%s/CIDSystemInfo<</Registry(Adobe)/Ordering(Japan1)/Supplement 0>>/DW 1000/FontDescriptor<</Type/FontDescriptor/FontName/X%s>>>>]>>"
def cid(name="MS-Mincho", emb=""): return CID % (name, name, emb)

def save(f, data):
    with open(f, "wb") as fh: fh.write(data)

class Check(unittest.TestCase):
    def run_on(self, data):
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, "a.pdf"); save(f, data); return m.check(f)
    def test_missing(self):
        r = self.run_on(pdf(cid())); self.assertEqual((r["status"], r["fonts"], r["pages"]), ("at-risk", ["MS-Mincho"], [1]))
    def test_embedded(self): self.assertEqual(self.run_on(pdf(cid(emb="/FontFile2 9 0 R")))["status"], "ok")
    def test_object_stream(self): self.assertEqual(self.run_on(pdf(cid(), packed=True))["fonts"], ["MS-Mincho"])
    def test_shift_jis_name(self):
        n = "".join("#%02X" % b for b in "ＭＳ明朝".encode("cp932")); self.assertEqual(self.run_on(pdf(cid(n)))["fonts"], ["ＭＳ明朝"])
    def test_latin_font(self): self.assertEqual(self.run_on(pdf("<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"))["status"], "ok")
    def test_form_xobject(self):
        x = "<</Type/XObject/Subtype/Form/Resources<</Font<</G " + cid("SimSun") + ">>>>>>"
        r = self.run_on(pdf("<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>", x, "/Resources<</XObject<</X 10 0 R>>>>")); self.assertEqual(r["fonts"], ["SimSun"])
    def test_annotation(self):
        x = "<</Type/Annot/AP<</N 11 0 R>>>>||<</Subtype/Form/Resources<</Font<</G " + cid("MS-Gothic") + ">>>>>>"
        r = self.run_on(pdf("<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>", x, "/Annots[10 0 R]")); self.assertEqual(r["fonts"], ["MS-Gothic"])
    def test_update_wins(self):
        """a font replaced by a later object stream: the newest copy counts, in both directions"""
        for old, new, want in ((cid(), cid(emb="/FontFile2 9 0 R"), "ok"), (cid(emb="/FontFile2 9 0 R"), cid(), "at-risk")):
            for packed in (False, True):
                z = zlib.compress(b"5 0 " + new.encode()); u = b"30 0 obj\n<</Type/ObjStm/N 1/First 4/Filter/FlateDecode/Length %d>>\nstream\n" % len(z) + z + b"\nendstream\nendobj\n"
                self.assertEqual(self.run_on(pdf(old, packed=packed)+u)["status"], want, (want, packed))
    def test_fonts_behind_a_mask_or_type3(self):
        plain = "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"; g = "<</Subtype/Form/Resources<</Font<</G " + cid() + ">>>>>>"
        self.assertEqual(self.run_on(pdf(plain, g, "/Resources<</ExtGState<</S<</SMask<</G 10 0 R>>>>>>>>"))["fonts"], ["MS-Mincho"])
        self.assertEqual(self.run_on(pdf("<</Type/Font/Subtype/Type3/Resources<</Font<</G " + cid() + ">>>>>>"))["fonts"], ["MS-Mincho"])
    def test_names(self):
        for n, want in (("NotoSansJP-Regular", "at-risk"), ("MicrosoftYaHei", "at-risk"), ("CenturyGothic", "ok"), ("FranklinGothic-Book", "ok")):
            self.assertEqual(self.run_on(pdf(cid(n).replace("UniJIS-UCS2-H", "Identity-H").replace("Japan1", "Identity")))["status"], want, n)
    def test_character_maps(self):
        self.assertEqual(self.run_on(pdf(cid()))["cmaps"], ["UniJIS-UCS2-H"])
        self.assertEqual(self.run_on(pdf(cid().replace("UniJIS-UCS2-H", "Identity-H")))["cmaps"], [])
        self.assertEqual(self.run_on(pdf("<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>"))["cmaps"], [])
    def test_odd_annotations(self):
        for a in ("true", "5", "[5 true (x)]"): self.assertEqual(self.run_on(pdf(cid(), page="/Annots " + a))["status"], "at-risk")
    def test_unreadable_folder_is_not_clean(self):
        with tempfile.TemporaryDirectory() as t:
            d = os.path.join(t, "x"); os.mkdir(d); os.chmod(d, 0)
            try: self.assertEqual(m.main([d]), 2)
            finally: os.chmod(d, 0o700)
    def test_garbage(self):
        for b in (b"", b"hello", b"%PDF-1.4\n1 0 obj <<", b"%PDF-1.4\n" + b"1 0 obj [" * 200, b"%PDF-1.4\n1 0 obj (" + b"(" * 5000):
            self.assertEqual(self.run_on(b)["status"], "unknown")
    def test_ciphers(self):
        p = bytes.fromhex("00112233445566778899aabbccddeeff")   # FIPS-197 and the usual RC4 vector
        for n, c in ((16, "69c4e0d86a7b0430d8cdb78070b4c55a"), (32, "8ea2b7ca516745bfeafc49904b496089")):
            a = m.AES(bytes(range(n))); self.assertEqual(a.encrypt(p).hex(), c); self.assertEqual(a.decrypt(bytes.fromhex(c)), p)
        self.assertEqual(m.rc4(b"Key", b"Plaintext").hex(), "bbf316e8d940af0ad3")

@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swift"), "needs macOS and swift")
class Redraw(unittest.TestCase):
    def redraw(self, src, t):
        o = os.path.join(t, "o.pdf"); r = subprocess.run(["swift", os.path.join(H, "../flatten.swift"), src, o, "100"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr); return o
    def dark(self, f, t):
        """how much of page 1 is not white"""
        b = os.path.join(t, "o.bmp"); subprocess.run(["sips", "-s", "format", "bmp", f, "--out", b], capture_output=True, check=True)
        with open(b, "rb") as fh: d = fh.read()
        return sum(x < 128 for x in d[int.from_bytes(d[10:14], "little"):])
    def test_missing_font_is_drawn(self):
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, "a.pdf"); save(f, pdf(cid())); o = self.redraw(f, t); self.assertEqual(m.check(o)["status"], "ok"); self.assertGreater(self.dark(o, t), 300)
    def test_annotation_is_drawn(self):
        c = "0 0 100 100 re f"; x = "<</Type/Annot/Subtype/Stamp/F 4/Rect[50 50 150 150]/AP<</N 11 0 R>>>>||<</Type/XObject/Subtype/Form/BBox[0 0 100 100]/Length %d>>\nstream\n%s\nendstream" % (len(c), c)
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, "a.pdf"); save(f, pdf("<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>", x, "/Annots[10 0 R]")); self.assertGreater(self.dark(self.redraw(f, t), t), 5000)

if __name__ == "__main__": unittest.main()
