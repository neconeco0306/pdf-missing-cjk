// Redraw a PDF's pages as images, so no reader needs the missing fonts. macOS only.
//   swift flatten.swift IN.pdf OUT.pdf [dpi]
// macOS draws the missing CJK fonts with its own; the output has no selectable text.
import Foundation
import PDFKit
import ImageIO

func fail(_ s: String) -> Never { FileHandle.standardError.write((s + "\n").data(using: .utf8)!); exit(2) }
let a = CommandLine.arguments
guard a.count >= 3 else { fail("usage: swift flatten.swift IN.pdf OUT.pdf [dpi]") }
let dpi = a.count > 3 ? (Double(a[3]) ?? 0) : 200
guard dpi >= 72, dpi <= 600 else { fail("dpi must be 72 to 600") }
if FileManager.default.fileExists(atPath: a[2]) { fail("\(a[2]) already exists") }
guard let doc = PDFDocument(url: URL(fileURLWithPath: a[1])), !doc.isLocked, doc.pageCount > 0 else { fail("cannot open \(a[1])") }
// Write under a temporary name, so a failure never leaves a half-finished PDF behind.
let part = a[2] + ".part"
func stop(_ s: String) -> Never { try? FileManager.default.removeItem(atPath: part); fail(s) }
if FileManager.default.fileExists(atPath: part) { fail("\(part) already exists") }
guard let out = CGContext(URL(fileURLWithPath: part) as CFURL, mediaBox: nil, nil) else { fail("cannot write \(a[2])") }
for i in 1...doc.pageCount {
    autoreleasepool {
        guard let page = doc.page(at: i - 1) else { stop("cannot read page \(i)") }
        let crop = page.bounds(for: .cropBox), turned = page.rotation % 180 != 0
        var box = CGRect(x: 0, y: 0, width: turned ? crop.height : crop.width, height: turned ? crop.width : crop.height)
        let k = dpi / 72, w = Int((box.width * k).rounded()), h = Int((box.height * k).rounded())
        guard w > 0, h > 0, w * h < 200_000_000, let c = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
              space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { stop("page \(i) is too large") }
        c.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1)); c.fill(CGRect(x: 0, y: 0, width: w, height: h))
        c.scaleBy(x: k, y: k)
        page.draw(with: .cropBox, to: c)            // PDFKit also draws form fields and stamps
        let jpg = NSMutableData()
        guard let img = c.makeImage(), let d = CGImageDestinationCreateWithData(jpg, "public.jpeg" as CFString, 1, nil) else { stop("cannot draw page \(i)") }
        CGImageDestinationAddImage(d, img, [kCGImageDestinationLossyCompressionQuality: 0.85] as CFDictionary)
        guard CGImageDestinationFinalize(d), let src = CGDataProvider(data: jpg),
              let small = CGImage(jpegDataProviderSource: src, decode: nil, shouldInterpolate: true, intent: .defaultIntent) else { stop("cannot draw page \(i)") }
        out.beginPage(mediaBox: &box); out.draw(small, in: box); out.endPage()
    }
}
out.closePDF()
do { try FileManager.default.moveItem(atPath: part, toPath: a[2]) } catch { stop("cannot write \(a[2])") }
print("\(doc.pageCount) pages -> \(a[2])")
