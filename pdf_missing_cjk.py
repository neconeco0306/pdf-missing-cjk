#!/usr/bin/env python3
"""Find PDFs whose Japanese / Chinese / Korean text can silently vanish.

A PDF may name a CJK font (MS-Gothic, SimSun, ...) without embedding it. Viewers on your
machine substitute a local font, so the page looks fine to you. A reader without such a
font, including some AI models' PDF input, may draw blanks and report no error.

    python3 pdf_missing_cjk.py FILE_OR_FOLDER ...  [--json]

Exit code: 0 = nothing at risk, 1 = at least one file at risk, 2 = some file could not be checked.
One file, no dependencies, no network access.
"""
import hashlib, json, os, re, struct, sys, zlib

MAX_OUT = 200_000_000          # stop decompression bombs
CJK_ORDER = {"Japan1", "Japan2", "KR", "GB1", "CNS1", "Korea1"}
CJK_CMAP = re.compile(r"JIS|RKSJ|EUC|GB|Big5|B5|ETen|HKscs|KSC|CNS|UniKS|UniAKR|^(Add|Ext|NWP|Hojo|Hankaku|Hiragana|Katakana|Roman|WP-Symbol|H$|V$)", re.I)
CJK_NAME = re.compile(r"gothic|mincho|meiryo|\bmeiryo|yu(go|min)|hiragino|kozuka|kozmin|kozgo|ryumin|heisei|sim(sun|hei)|ming(liu)?|nsimsun|kaiti|fangsong|batang|dotum|gulim|malgun|noto(sans|serif).*(cjk|jp|kr|sc|tc|hk)|yahei|jhenghei|dengxian|pingfang|[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3]|sourcehan|stsong|stheiti|msung|mhei|hysmyeongjo|hygothic|ipa(ex)?(m|g)", re.I)

LATIN_GOTHIC = re.compile(r"(century|franklin|letter|news|trade|copperplate|bank|urw|avant ?garde|itc|highway|league|pathway|special|engravers)[\s_-]*gothic", re.I)


class Name(str): pass
class Ref(int): pass
class Bad(Exception): pass


ESC = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}
def unescape(b):
    if b"\\" not in b: return b
    return re.sub(rb"\\([0-7]{1,3}|\r\n|.)", lambda m: bytes([int(m[1], 8) & 255]) if m[1][:1].isdigit() and m[1] < b"8"
                  else ESC.get(m[1], b"" if m[1] in (b"\n", b"\r", b"\r\n") else m[1]), b, flags=re.S)


# --- Decryption with the empty password: what every viewer does for "no editing" files. ---
def rc4(key, data):
    S = list(range(256)); j = 0; out = bytearray()
    for i in range(256): j = (j+S[i]+key[i % len(key)]) & 255; S[i], S[j] = S[j], S[i]
    i = j = 0
    for c in data: i = (i+1) & 255; j = (j+S[i]) & 255; S[i], S[j] = S[j], S[i]; out.append(c ^ S[(S[i]+S[j]) & 255])
    return bytes(out)


def _tables():
    x2 = lambda a: ((a << 1) ^ (0x11B if a & 128 else 0)) & 255
    log, exp, x = [0]*256, [0]*512, 1
    for i in range(255): exp[i] = exp[i+255] = x; log[x] = i; x ^= x2(x)
    box = [0]*256
    for a in range(256):
        v = exp[255-log[a]] if a else 0; r = v
        for _ in range(4): v = ((v << 1) | (v >> 7)) & 255; r ^= v
        box[a] = r ^ 0x63
    inv = [0]*256
    for a, b in enumerate(box): inv[b] = a
    mul = lambda n: [exp[log[n]+log[a]] if a else 0 for a in range(256)]
    return box, inv, {n: mul(n) for n in (2, 3, 9, 11, 13, 14)}
BOX, INV, MUL = _tables()


class AES:
    def __init__(self, key):
        nk = len(key)//4; self.rounds = nk+6; w = [list(key[i:i+4]) for i in range(0, len(key), 4)]; rcon = 1
        for i in range(nk, 4*(self.rounds+1)):
            t = list(w[-1])
            if i % nk == 0: t = [BOX[b] for b in t[1:]+t[:1]]; t[0] ^= rcon; rcon = MUL[2][rcon]
            elif nk > 6 and i % nk == 4: t = [BOX[b] for b in t]
            w.append([a ^ b for a, b in zip(w[i-nk], t)])
        self.k = [sum(w[i:i+4], []) for i in range(0, len(w), 4)]
        self.enc_shift = [(i+4*(i % 4)) % 16 for i in range(16)]; self.dec_shift = [(i-4*(i % 4)) % 16 for i in range(16)]

    def encrypt(self, b):
        s = [a ^ k for a, k in zip(b, self.k[0])]; m2, m3 = MUL[2], MUL[3]
        for r in range(1, self.rounds+1):
            s = [BOX[s[i]] for i in self.enc_shift]
            if r < self.rounds:
                o = []
                for c in range(0, 16, 4):
                    a, b_, c_, d = s[c:c+4]; o += [m2[a]^m3[b_]^c_^d, a^m2[b_]^m3[c_]^d, a^b_^m2[c_]^m3[d], m3[a]^b_^c_^m2[d]]
                s = o
            s = [a ^ k for a, k in zip(s, self.k[r])]
        return bytes(s)

    def decrypt(self, b):
        s = [a ^ k for a, k in zip(b, self.k[-1])]; m9, mb, md, me = MUL[9], MUL[11], MUL[13], MUL[14]
        for r in range(self.rounds-1, -1, -1):
            s = [INV[s[i]] ^ k for i, k in zip(self.dec_shift, self.k[r])]
            if r:
                o = []
                for c in range(0, 16, 4):
                    a, b_, c_, d = s[c:c+4]; o += [me[a]^mb[b_]^md[c_]^m9[d], m9[a]^me[b_]^mb[c_]^md[d], md[a]^m9[b_]^me[c_]^mb[d], mb[a]^md[b_]^m9[c_]^me[d]]
                s = o
        return bytes(s)

    def cbc(self, data, iv, enc=False):
        out = bytearray()
        for i in range(0, len(data)-15, 16):
            b = data[i:i+16]
            if enc: iv = self.encrypt(bytes(x ^ y for x, y in zip(b, iv))); out += iv
            else: out += bytes(x ^ y for x, y in zip(self.decrypt(b), iv)); iv = b
        return bytes(out)


PAD = bytes.fromhex("28BF4E5E4E758A4164004E56FFFA01082E2E00B6D0683E802F0CA9FE6453697A")


class Crypt:
    def __init__(self, pdf, d, fid):
        g = lambda k, v=None: (lambda x: v if x is None else x)(pdf.get(d.get(k)))
        if g("Filter") != "Standard": raise Bad("encrypted")
        R, V = g("R", 0), g("V", 0); n = g("Length", 40)//8; self.kind = self.text_kind = "V2"
        if V in (4, 5):
            cf = pdf.dict(pdf.dict(d.get("CF")).get(g("StmF", "Identity"))); self.kind = pdf.get(cf.get("CFM")) or "None"; n = 16
            self.text_kind = pdf.get(pdf.dict(pdf.dict(d.get("CF")).get(g("StrF", "Identity"))).get("CFM")) or "None"
        elif V == 1: n = 5
        O, U = g("O"), g("U")
        if R in (5, 6):
            if self.hash(b"", U[32:40], R) != U[:32]: raise Bad("needs a password")
            self.key = AES(self.hash(b"", U[40:48], R)).cbc(g("UE")[:32], bytes(16)); return
        h = hashlib.md5(PAD+O[:32]+struct.pack("<I", g("P", 0) & 0xFFFFFFFF)+fid+(b"\xff"*4 if R >= 4 and g("EncryptMetadata", True) is False else b"")).digest()
        if R >= 3:
            for _ in range(50): h = hashlib.md5(h[:n]).digest()
        self.key = h[:n]
        if R >= 3:
            t = hashlib.md5(PAD+fid).digest()
            for i in range(20): t = rc4(bytes(k ^ i for k in self.key), t)
            ok = t == U[:16]
        else: ok = rc4(self.key, PAD) == U[:32]
        if not ok: raise Bad("needs a password")

    @staticmethod
    def hash(pw, salt, R):
        k = hashlib.sha256(pw+salt).digest()
        if R == 5: return k
        i = 0
        while True:
            e = AES(k[:16]).cbc((pw+k)*64, k[16:32], True)
            k = (hashlib.sha256, hashlib.sha384, hashlib.sha512)[sum(e[:16]) % 3](e).digest(); i += 1
            if i >= 64 and e[-1] <= i-32: return k[:32]

    def stream(self, raw, num, gen, text=False):
        kind = self.text_kind if text else self.kind
        if kind in ("None", "Identity"): return raw
        k = self.key
        if kind != "AESV3":
            k = hashlib.md5(k+struct.pack("<I", num)[:3]+struct.pack("<I", gen)[:2]+(b"sAlT" if kind == "AESV2" else b"")).digest()[:min(len(k)+5, 16)]
        if kind == "V2": return rc4(k, raw)
        out = AES(k).cbc(raw[16:], raw[:16])
        return out[:-out[-1]] if text and out else out


class Lexer:
    """Reads one PDF object starting at a byte offset."""
    def __init__(self, b, i=0): self.b, self.i = b, i

    SKIP = re.compile(rb"(?:[\0\t\n\f\r ]+|%[^\r\n]*)*")
    WORD = re.compile(rb"[^\0\t\n\f\r ()<>\[\]{}/%]*")
    STR = re.compile(rb"[()\\]")

    def skip(self):
        self.i = self.SKIP.match(self.b, self.i).end()
        if self.i >= len(self.b): raise Bad("end of data")

    def word(self):
        m = self.WORD.match(self.b, self.i); self.i = m.end()
        return m[0]

    def read(self, depth=0):
        if depth > 60: raise Bad("too deep")
        self.skip(); b = self.b; c = b[self.i:self.i+1]
        if c == b"/":
            self.i += 1
            raw = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m[1], 16)]), self.word())
            for enc in ("utf-8", "cp932", "latin-1"):       # font names are often raw Shift_JIS
                try: return Name(raw.decode(enc))
                except UnicodeDecodeError: pass
        if b[self.i:self.i+2] == b"<<":
            self.i += 2; d = {}
            while True:
                self.skip()
                if b[self.i:self.i+2] == b">>": self.i += 2; return d
                k = self.read(depth+1)
                if not isinstance(k, Name): raise Bad("bad dictionary")
                self.skip()
                if b[self.i:self.i+2] == b">>": self.i += 2; return d
                d[k] = self.read(depth+1)
        if c == b"[":
            self.i += 1; a = []
            while True:
                self.skip()
                if b[self.i:self.i+1] == b"]": self.i += 1; return a
                a.append(self.read(depth+1))
        if c == b"(":
            s = self.i; n = 0; at = s
            while True:
                m = self.STR.search(b, at, s+2_000_000)
                if not m: break
                at = m.end()
                if m[0] == b"\\": at += 1
                elif m[0] == b"(": n += 1
                else:
                    n -= 1
                    if n == 0: self.i = at; return unescape(b[s+1:at-1])
            raise Bad("open string")
        if c == b"<":
            e = b.find(b">", self.i)
            if e < 0: raise Bad("open hex string")
            h = re.sub(rb"[^0-9A-Fa-f]", b"", b[self.i+1:e]); self.i = e+1
            return bytes.fromhex((h + b"0"*(len(h) % 2)).decode())
        w = self.word()
        if not w: raise Bad("unexpected byte")
        if w.isdigit():
            m = re.compile(rb"[\0\t\n\f\r ]+(\d+)[\0\t\n\f\r ]+R(?![A-Za-z0-9])").match(b, self.i)
            if m: self.i = m.end(); return Ref(int(w))
        try: return int(w)
        except ValueError: pass
        try: return float(w)
        except ValueError: return {b"true": True, b"false": False, b"null": None}.get(w, w)


class PDF:
    def __init__(self, data):
        if b"%PDF-" not in data[:2048]: raise Bad("not a PDF")
        self.data, self.objs, self.streams, self.at, self.gen = data, {}, {}, {}, {}
        self.crypt = None; trailers = []
        # Scan for objects instead of trusting the xref table: broken tables are common.
        packed = {}; pos = 0; head = re.compile(rb"(?<![0-9])(\d{1,10})[\0\t\n\f\r ]+(\d{1,5})[\0\t\n\f\r ]+obj(?![a-z])")
        while True:
            m = head.search(data, pos)
            if not m: break
            pos = m.end(); lx = Lexer(data, pos)
            try: o = lx.read()
            except (Bad, IndexError): continue
            n = int(m[1]); self.objs[n] = o; self.at[n] = m.start(); self.gen[n] = int(m[2]); pos = max(pos, lx.i)
            self.streams.pop(n, None)
            if isinstance(o, dict):
                s = re.compile(rb"[\0\t\n\f\r ]*stream(\r\n|\n|\r)?").match(data, lx.i)
                if s:
                    L = o.get("Length")
                    e = s.end()+L if type(L) is int and L >= 0 and re.match(rb"\s*endstream", data[s.end()+L:s.end()+L+20]) else data.find(b"endstream", s.end())
                    if e < 0: e = len(data)
                    self.streams[n] = (s.end(), e); pos = e
                    if o.get("Type") == "ObjStm": packed[m.start()] = (n, o, self.streams[n])
                    if o.get("Type") == "XRef": trailers.append((m.start(), o))
        for m in re.finditer(rb"trailer", data):
            try: t = Lexer(data, m.end()).read()
            except (Bad, IndexError): continue
            if isinstance(t, dict): trailers.append((m.start(), t))
        trailers = [t for _, t in sorted(trailers, key=lambda x: x[0])]
        locked = [t for t in trailers if t.get("Encrypt") is not None]
        if locked:
            fid = next((i[0] for i in (self.get(t.get("ID")) for t in locked) if isinstance(i, list) and i and isinstance(i[0], bytes)), b"")
            try: self.crypt = Crypt(self, self.dict(locked[-1]["Encrypt"]), fid)
            except (TypeError, IndexError, AttributeError): raise Bad("encrypted")
            if self.crypt:
                for n, o in self.objs.items(): self.decrypt_ordering(o, n)
        self.trailers = trailers; self.unread = 0
        for at, x in sorted(packed.items()):
            try: self.unpack(at, *x)
            except (Bad, zlib.error, ValueError, IndexError): self.unread += 1

    def decrypt_ordering(self, o, n, depth=0):
        """strings in an encrypted file are encrypted too; this is the only one we read"""
        if depth > 60: return
        if isinstance(o, dict):
            if isinstance(o.get("Ordering"), bytes): o["Ordering"] = self.crypt.stream(o["Ordering"], n, self.gen.get(n, 0), text=True)
            o = list(o.values())
        if isinstance(o, list):
            for x in o: self.decrypt_ordering(x, n, depth+1)

    def unpack(self, at, n, d, span):
        a, e = span; f = self.get(d.get("Filter")); raw = self.data[a:e]
        if self.crypt: raw = self.crypt.stream(raw, n, 0)
        if isinstance(f, list): f = f[0] if len(f) == 1 else ("many" if f else None)
        if f == "FlateDecode":
            z = zlib.decompressobj(); raw = z.decompress(raw, MAX_OUT)
            if z.unconsumed_tail: raise Bad("too large")
        elif f is not None: raise Bad("filter")
        first, cnt = self.get(d.get("First")), self.get(d.get("N"))
        if type(first) is not int or type(cnt) is not int: raise Bad("object stream")
        nums = [int(x) for x in raw[:first].split()[:2*cnt]]
        for num, off in zip(nums[::2], nums[1::2]):
            if self.at.get(num, -1) > at: continue           # an update further down the file wins
            self.objs[num] = Lexer(raw, first+off).read(); self.at[num] = at; self.streams.pop(num, None)

    def get(self, o):
        for _ in range(20):
            if not isinstance(o, Ref): return o
            o = self.objs.get(int(o))
        return None

    def dict(self, o):
        o = self.get(o); return o if isinstance(o, dict) else {}

    def pages(self):
        roots = [self.objs[n] for n in sorted(self.objs, key=self.at.get) if isinstance(self.objs[n], dict) and self.objs[n].get("Type") == "Catalog"]
        roots += [d for d in (self.dict(t.get("Root")) for t in self.trailers) if self.dict(d.get("Pages"))]
        self.root = roots[-1] if roots else {}
        out = []; seen = set()
        def walk(ref, res, depth):
            if depth > 60 or (isinstance(ref, Ref) and int(ref) in seen): return
            if isinstance(ref, Ref): seen.add(int(ref))
            d = self.dict(ref); res = d.get("Resources", res); kids = self.get(d.get("Kids"))
            if isinstance(kids, list): [walk(k, res, depth+1) for k in kids]
            elif d: out.append((d, res))
        if roots: walk(roots[-1].get("Pages"), None, 0)
        return out

    def fonts(self, res, seen, depth=0):
        """fonts reachable from a resource dictionary, including forms and patterns"""
        r = self.dict(res)
        for f in self.dict(r.get("Font")).values():
            f = self.dict(f); yield f
            if "Resources" in f and depth <= 12 and id(f) not in seen: seen.add(id(f)); yield from self.fonts(f["Resources"], seen, depth+1)
        if depth > 12: return
        for x in self.dict(r.get("ExtGState")).values():
            x = self.dict(self.dict(self.dict(x).get("SMask")).get("G"))
            if "Resources" in x and id(x) not in seen: seen.add(id(x)); yield from self.fonts(x["Resources"], seen, depth+1)
        for kind in ("XObject", "Pattern"):
            for x in self.dict(r.get(kind)).values():
                key = int(x) if isinstance(x, Ref) else id(x)
                if key in seen: continue
                seen.add(key); d = self.dict(x)
                if "Resources" in d: yield from self.fonts(d["Resources"], seen, depth+1)

    def field_font(self, a):
        """the font a viewer uses to draw a filled-in form field that has no picture of its own"""
        form = self.dict(self.root.get("AcroForm")); got = {}; x = a
        for _ in range(20):
            for k in ("V", "DA"): got.setdefault(k, self.get(x.get(k)))
            if got["V"] is None: got.pop("V")
            if got["DA"] is None: got.pop("DA")
            x = self.dict(x.get("Parent"))
            if not x: break
        da = got.get("DA") or self.get(form.get("DA"))
        if not got.get("V") or not isinstance(da, bytes): return {}
        m = re.search(rb"/([^\s/]+)\s+[-\d.]+\s+Tf", da)
        return self.dict(self.dict(self.dict(form.get("DR")).get("Font")).get(m[1].decode("latin-1"))) if m else {}

    def risky(self, f):
        """name of a CJK font that is not embedded, or None"""
        sub = self.get(f.get("Subtype")); base = str(self.get(f.get("BaseFont")) or "(no name)"); enc = self.get(f.get("Encoding"))
        if sub == "Type0":
            kids = self.get(f.get("DescendantFonts")); d = self.dict(kids[0]) if isinstance(kids, list) and kids else {}
            order = self.get(self.dict(d.get("CIDSystemInfo")).get("Ordering")); order = order.decode("latin-1").strip("\0") if isinstance(order, bytes) else ""
            cjk = order in CJK_ORDER or (isinstance(enc, Name) and bool(CJK_CMAP.search(enc)) and not enc.startswith("Identity")) or (bool(CJK_NAME.search(base)) and not LATIN_GOTHIC.search(base))
        elif sub in ("TrueType", "Type1", "MMType1"): d = f; cjk = False   # single-byte fonts cannot hold CJK text by themselves
        else: return None
        fd = self.dict(d.get("FontDescriptor"))
        if any(k in fd for k in ("FontFile", "FontFile2", "FontFile3")): return None
        return base if cjk else None

    def cmap(self, f):
        """name of the predefined character map a font relies on, or None"""
        enc = self.get(f.get("Encoding"))
        return str(enc) if self.get(f.get("Subtype")) == "Type0" and isinstance(enc, Name) and not enc.startswith("Identity") else None


def check(path):
    r = {"file": path, "status": "ok", "fonts": [], "pages": [], "cmaps": []}
    try:
        with open(path, "rb") as fh: p = PDF(fh.read())
        pg = p.pages(); r["page_count"] = len(pg)
        for i, (d, res) in enumerate(pg, 1):
            seen = set(); src = list(p.fonts(res, seen))
            notes = p.get(d.get("Annots"))
            for a in map(p.dict, notes if isinstance(notes, list) else []):          # form fields and stamps carry their own fonts
                if a.get("Subtype") == "Widget" and not p.dict(a.get("AP")): src.append(p.field_font(a))
                for ap in p.dict(a.get("AP")).values():
                    s = p.dict(ap)
                    for x in ([s] if "Resources" in s else [p.dict(v) for v in s.values()]):
                        if "Resources" in x: src += p.fonts(x["Resources"], seen)
            r["cmaps"] = sorted(set(r["cmaps"]) | {n for n in map(p.cmap, src) if n})
            bad = sorted({n for n in map(p.risky, src) if n})
            if bad: r["pages"].append(i); r["fonts"] = sorted(set(r["fonts"]) | set(bad))
        if r["fonts"]: r["status"] = "at-risk"
        elif not pg or p.unread: r["status"] = "unknown"; r["reason"] = "could not read its structure"
    except (Bad, OSError) as e: r["status"] = "unknown"; r["reason"] = str(e)
    except Exception as e: r["status"] = "unknown"; r["reason"] = f"could not read its structure ({type(e).__name__})"   # one odd file must not stop a folder scan
    return r


def spans(a):
    out = []
    for n in a:
        if out and out[-1][1] == n-1: out[-1][1] = n
        else: out.append([n, n])
    return ", ".join(str(x) if x == y else f"{x}-{y}" for x, y in out)


def main(argv):
    as_json = "--json" in argv; args = [a for a in argv if a != "--json"]
    if not args or "-h" in args or "--help" in args: print(__doc__.strip()); return 0 if args else 2
    files = []; closed = []
    for a in args:
        if os.path.isdir(a):
            for d, _, fs in sorted(os.walk(a, onerror=closed.append)): files += [os.path.join(d, f) for f in sorted(fs) if f.lower().endswith(".pdf")]
        else: files.append(a)
    rs = []
    for f in files:
        r = check(f); rs.append(r)
        if as_json: continue
        if r["status"] == "at-risk": print(f"AT RISK  {f}\n         not embedded: {', '.join(r['fonts'])}   pages: {spans(r['pages'])}")
        elif r["status"] == "unknown": print(f"UNKNOWN  {f}\n         {r['reason']}")
        elif len(files) == 1 or r["cmaps"]: print(f"OK       {f}")
        if r["cmaps"]: print(f"         needs character maps (pdf.js: cMapUrl): {', '.join(r['cmaps'])}")
    for e in closed: print(f"CANNOT OPEN FOLDER  {e.filename}: {e.strerror}", file=sys.stderr)
    c = {s: sum(r["status"] == s for r in rs) for s in ("ok", "at-risk", "unknown")}
    if as_json: print(json.dumps(rs, ensure_ascii=False, indent=1))
    elif len(files) != 1: print(f"{len(files)} files: {c['at-risk']} at risk, {c['unknown']} not checked, {c['ok']} ok")
    return 1 if c["at-risk"] else 2 if c["unknown"] or closed or not files else 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
