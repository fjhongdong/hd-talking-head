import CoreVideo
import Foundation
import Vision

enum MatteError: Error {
    case invalidInput, incompleteFrame, unavailableBuffer, missingMask, changedMaskSize
}

@available(macOS 14.0, *)
final class ForegroundOcclusion {
    private let foreground = VNGenerateForegroundInstanceMaskRequest()

    func includeHeldObjects(_ frame: CVPixelBuffer, in person: inout Data, width: Int, height: Int) throws {
        guard let firstPersonPixel = person.firstIndex(where: { $0 >= 160 }) else { return }
        let handler = VNImageRequestHandler(cvPixelBuffer: frame)
        try handler.perform([foreground])
        guard let observation = foreground.results?.first, !observation.allInstances.isEmpty else { return }
        let mask = try observation.generateScaledMaskForImage(forInstances: observation.allInstances, from: handler)
        guard CVPixelBufferGetPixelFormatType(mask) == kCVPixelFormatType_OneComponent32Float else {
            throw MatteError.missingMask
        }
        CVPixelBufferLockBaseAddress(mask, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(mask, .readOnly) }
        guard let address = CVPixelBufferGetBaseAddress(mask) else { throw MatteError.unavailableBuffer }
        let maskWidth = CVPixelBufferGetWidth(mask)
        let maskHeight = CVPixelBufferGetHeight(mask)
        let stride = CVPixelBufferGetBytesPerRow(mask)
        // Supplemental instances matter beside the shoulders and torso, where
        // a held object can be in front of the text but outside the person mask.
        let shoulderStart = min(height, firstPersonPixel / width + height * 14 / 100)
        let horizontalPadding = width / 18
        person.withUnsafeMutableBytes { (bytes: UnsafeMutableRawBufferPointer) in
            let pixels = bytes.bindMemory(to: UInt8.self)
            for y in shoulderStart..<height {
                let rowStart = y * width
                let body = pixels[rowStart..<(rowStart + width)]
                guard let left = body.firstIndex(where: { $0 >= 160 }),
                      let right = body.lastIndex(where: { $0 >= 160 }) else { continue }
                let instanceRow = address.advanced(by: (y * maskHeight / height) * stride)
                    .assumingMemoryBound(to: Float.self)
                for index in max(rowStart, left - horizontalPadding)...min(rowStart + width - 1, right + horizontalPadding) {
                    let x = index - rowStart
                    let opacity = UInt8((255 * max(0, min(1, instanceRow[x * maskWidth / width]))).rounded())
                    pixels[index] = max(pixels[index], opacity)
                }
            }
        }
    }
}

func render() throws {
    let arguments = CommandLine.arguments
    guard arguments.count == 4, let width = Int(arguments[1]), let height = Int(arguments[2]),
          width > 0, height > 0 else { throw MatteError.invalidInput }
    let source = try FileHandle(forReadingFrom: URL(fileURLWithPath: arguments[3]))
    defer { try? source.close() }
    let output = FileHandle.standardOutput
    let stride = width * 4
    var inputBuffer: CVPixelBuffer?
    let attributes = [kCVPixelBufferIOSurfacePropertiesKey as String: [:]] as CFDictionary
    guard CVPixelBufferCreate(kCFAllocatorDefault, width, height, kCVPixelFormatType_32BGRA,
                              attributes, &inputBuffer) == kCVReturnSuccess,
          let frame = inputBuffer else { throw MatteError.unavailableBuffer }

    let request = VNGeneratePersonSegmentationRequest()
    request.qualityLevel = .balanced
    request.outputPixelFormat = kCVPixelFormatType_OneComponent8
    let handler = VNSequenceRequestHandler()
    let includeHeldObjects: ((CVPixelBuffer, inout Data, Int, Int) throws -> Void)? = {
        if #available(macOS 14.0, *) { return ForegroundOcclusion().includeHeldObjects }
        return nil
    }()
    var maskSize: (Int, Int)?
    while let pixels = try source.read(upToCount: stride * height), !pixels.isEmpty {
        guard pixels.count == stride * height else { throw MatteError.incompleteFrame }
        try autoreleasepool {
            CVPixelBufferLockBaseAddress(frame, [])
            let frameStride = CVPixelBufferGetBytesPerRow(frame)
            guard let destination = CVPixelBufferGetBaseAddress(frame) else {
                CVPixelBufferUnlockBaseAddress(frame, [])
                throw MatteError.unavailableBuffer
            }
            pixels.withUnsafeBytes { (bytes: UnsafeRawBufferPointer) in
                for row in 0..<height {
                    destination.advanced(by: row * frameStride).copyMemory(
                        from: bytes.baseAddress!.advanced(by: row * stride), byteCount: stride)
                }
            }
            CVPixelBufferUnlockBaseAddress(frame, [])

            try handler.perform([request], on: frame)
            guard let mask = request.results?.first?.pixelBuffer else { throw MatteError.missingMask }
            let maskWidth = CVPixelBufferGetWidth(mask)
            let maskHeight = CVPixelBufferGetHeight(mask)
            if let expected = maskSize {
                guard expected == (maskWidth, maskHeight) else { throw MatteError.changedMaskSize }
            } else {
                maskSize = (maskWidth, maskHeight)
                try output.write(contentsOf: Data("\(maskWidth) \(maskHeight)\n".utf8))
            }
            CVPixelBufferLockBaseAddress(mask, .readOnly)
            defer { CVPixelBufferUnlockBaseAddress(mask, .readOnly) }
            guard let address = CVPixelBufferGetBaseAddress(mask) else { throw MatteError.unavailableBuffer }
            let maskStride = CVPixelBufferGetBytesPerRow(mask)
            var packed = Data(capacity: maskWidth * maskHeight)
            for row in 0..<maskHeight {
                packed.append(address.advanced(by: row * maskStride).assumingMemoryBound(to: UInt8.self),
                              count: maskWidth)
            }
            try includeHeldObjects?(frame, &packed, maskWidth, maskHeight)
            try output.write(contentsOf: packed)
        }
    }
    guard maskSize != nil else { throw MatteError.invalidInput }
}

do {
    try render()
} catch {
    FileHandle.standardError.write(Data("Person matte: \(error)\n".utf8))
    exit(1)
}
