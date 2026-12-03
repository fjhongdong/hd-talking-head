import CoreVideo
import Foundation
import Vision

enum MatteError: Error {
    case invalidInput, incompleteFrame, unavailableBuffer, missingMask, changedMaskSize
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
