import CoreGraphics
import CoreImage
import Foundation
import ImageIO
import UIKit
import Vision

// MARK: - Models

/// Stage of the multi-pass Vision decoding pipeline that produced a detection.
public enum QRDecodeStage: String, Codable, Sendable, Hashable {
    case visionFast = "vision_fast"
    case visionInverted = "vision_inverted"
    case visionContrast = "vision_contrast"
    case visionUpscaled = "vision_upscaled"
    case visionTiled = "vision_tiled"
}

/// Normalized 2D point in top-left image coordinate space (`0.0 ... 1.0`).
public struct NormalizedPoint: Codable, Sendable, Hashable {
    public let x: Double
    public let y: Double

    public init(x: Double, y: Double) {
        self.x = min(max(x, 0.0), 1.0)
        self.y = min(max(y, 0.0), 1.0)
    }

    public init(cgPoint: CGPoint) {
        self.init(x: Double(cgPoint.x), y: Double(cgPoint.y))
    }

    public var cgPoint: CGPoint {
        CGPoint(x: x, y: y)
    }
}

/// Normalized axis-aligned bounding box in top-left image coordinate space (`0.0 ... 1.0`).
public struct NormalizedRect: Codable, Sendable, Hashable {
    public let x: Double
    public let y: Double
    public let width: Double
    public let height: Double

    public init(x: Double, y: Double, width: Double, height: Double) {
        let clampedX = min(max(x, 0.0), 1.0)
        let clampedY = min(max(y, 0.0), 1.0)
        let clampedW = min(max(width, 0.0), 1.0 - clampedX)
        let clampedH = min(max(height, 0.0), 1.0 - clampedY)
        self.x = clampedX
        self.y = clampedY
        self.width = clampedW
        self.height = clampedH
    }

    public var cgRect: CGRect {
        CGRect(x: x, y: y, width: width, height: height)
    }

    public var area: Double {
        max(0.0, width) * max(0.0, height)
    }

    /// Converts Vision's bottom-left normalized rect to standard top-left UIKit/SwiftUI normalized rect.
    public static func fromVisionBoundingBox(_ visionBox: CGRect) -> NormalizedRect {
        NormalizedRect(
            x: Double(visionBox.origin.x),
            y: Double(1.0 - visionBox.origin.y - visionBox.size.height),
            width: Double(visionBox.size.width),
            height: Double(visionBox.size.height)
        )
    }

    /// Computes Intersection over Union with another normalized rect.
    public func iou(with other: NormalizedRect) -> Double {
        let interLeft = max(x, other.x)
        let interTop = max(y, other.y)
        let interRight = min(x + width, other.x + other.width)
        let interBottom = min(y + height, other.y + other.height)
        let interW = max(0.0, interRight - interLeft)
        let interH = max(0.0, interBottom - interTop)
        let interArea = interW * interH
        let unionArea = area + other.area - interArea
        guard unionArea > 1e-9 else { return 0.0 }
        return interArea / unionArea
    }
}

/// A single QR or MicroQR code detected by Apple Vision.
public struct QRDetectionResult: Identifiable, Codable, Sendable, Hashable {
    public let id: UUID
    public let rawText: String
    public let symbology: String
    public let boundingBox: NormalizedRect
    public let corners: [NormalizedPoint]
    public let confidence: Float
    public let stage: QRDecodeStage

    public init(
        id: UUID = UUID(),
        rawText: String,
        symbology: String,
        boundingBox: NormalizedRect,
        corners: [NormalizedPoint],
        confidence: Float,
        stage: QRDecodeStage
    ) {
        self.id = id
        self.rawText = rawText
        self.symbology = symbology
        self.boundingBox = boundingBox
        self.corners = corners
        self.confidence = confidence
        self.stage = stage
    }
}

/// Aggregate result of scanning a single frame or screenshot.
public struct QRScanBatch: Sendable {
    public let detections: [QRDetectionResult]
    public let elapsedMs: Double
    public let imageWidth: Int
    public let imageHeight: Int

    public init(detections: [QRDetectionResult], elapsedMs: Double, imageWidth: Int, imageHeight: Int) {
        self.detections = detections
        self.elapsedMs = elapsedMs
        self.imageWidth = imageWidth
        self.imageHeight = imageHeight
    }

    public var isEmpty: Bool { detections.isEmpty }
}

public enum QRVisionDecoderError: LocalizedError, Sendable {
    case invalidImageData
    case cgImageUnavailable
    case visionFailed(String)

    public var errorDescription: String? {
        switch self {
        case .invalidImageData:
            return "Unable to decode image data."
        case .cgImageUnavailable:
            return "Unable to obtain CGImage representation."
        case .visionFailed(let reason):
            return "Apple Vision barcode detection failed: \(reason)"
        }
    }
}

// MARK: - Hardware-Accelerated Multi-Stage Vision Decoder

/// Hardware-accelerated QR & MicroQR decoder powered by Apple Vision (`VNDetectBarcodesRequest`).
///
/// Pipeline stages:
/// 1. `visionFast`: Direct Neural Engine / GPU pass on original `CGImage`.
/// 2. `visionInverted`: Color-inverted pass (`CIColorInvert`) for dark-mode white-on-black QR codes.
/// 3. `visionContrast`: Grayscale high-contrast + unsharp mask pass for low-contrast / blurry captures.
/// 4. `visionUpscaled`: 2x Lanczos upscale for tiny QR codes on dense Retina screenshots.
/// 5. `visionTiled`: Overlapping 2x2 tiles + center ROI crop with bbox remapping into normalized full-frame space.
public final class QRVisionDecoder: @unchecked Sendable {
    public static let shared = QRVisionDecoder()

    private let ciContext: CIContext

    public init() {
        self.ciContext = CIContext(options: [
            .useSoftwareRenderer: false,
            .priorityRequestLow: false,
            .cacheIntermediates: false
        ])
    }

    // MARK: Public Async Entry Points

    /// Decodes QR / MicroQR codes from raw PNG, JPEG, or HEIC bytes.
    public func decode(data: Data, deep: Bool = false) async throws -> QRScanBatch {
        guard let image = UIImage(data: data) else {
            throw QRVisionDecoderError.invalidImageData
        }
        return try await decode(image: image, deep: deep)
    }

    /// Decodes QR / MicroQR codes from a file URL.
    public func decode(fileURL: URL, deep: Bool = false) async throws -> QRScanBatch {
        let data = try Data(contentsOf: fileURL)
        return try await decode(data: data, deep: deep)
    }

    /// Decodes QR / MicroQR codes from a `UIImage`, respecting EXIF orientation.
    public func decode(image: UIImage, deep: Bool = false) async throws -> QRScanBatch {
        let orientation = CGImagePropertyOrientation(image.imageOrientation)
        if let cgImage = image.cgImage {
            return try await decode(cgImage: cgImage, orientation: orientation, deep: deep)
        }
        if let ciImage = image.ciImage,
           let rendered = ciContext.createCGImage(ciImage, from: ciImage.extent) {
            return try await decode(cgImage: rendered, orientation: orientation, deep: deep)
        }
        throw QRVisionDecoderError.cgImageUnavailable
    }

    /// Decodes QR / MicroQR codes from a `CGImage` on a high-priority background task.
    public func decode(
        cgImage: CGImage,
        orientation: CGImagePropertyOrientation = .up,
        deep: Bool = false
    ) async throws -> QRScanBatch {
        try await Task.detached(priority: .userInitiated) { [self] in
            try self.decodeSync(cgImage: cgImage, orientation: orientation, deep: deep)
        }.value
    }

    // MARK: Synchronous Core Pipeline

    /// Synchronous multi-pass Vision pipeline suitable for background queues and extensions.
    public func decodeSync(
        cgImage: CGImage,
        orientation: CGImagePropertyOrientation = .up,
        deep: Bool = false
    ) throws -> QRScanBatch {
        let startTime = CFAbsoluteTimeGetCurrent()
        let uprightImage = normalizeOrientationIfNeeded(cgImage: cgImage, orientation: orientation)
        let imgW = uprightImage.width
        let imgH = uprightImage.height

        var collected: [QRDetectionResult] = []

        // Stage 1: Direct hardware-accelerated Vision pass.
        let stage1 = try runVisionPass(on: uprightImage, stage: .visionFast, regionOffset: .zero, regionScale: CGSize(width: 1, height: 1))
        collected.append(contentsOf: stage1)

        // Stage 2: Inverted colors pass (dark-mode / light-on-dark QR codes).
        if collected.isEmpty || deep {
            if let inverted = makeInvertedCGImage(from: uprightImage) {
                let stage2 = try runVisionPass(on: inverted, stage: .visionInverted, regionOffset: .zero, regionScale: CGSize(width: 1, height: 1))
                collected.append(contentsOf: stage2)
            }
        }

        // Stage 3: High-contrast + sharpen pass (faint, translucent, or low-contrast overlays).
        if collected.isEmpty || deep {
            if let enhanced = makeContrastEnhancedCGImage(from: uprightImage) {
                let stage3 = try runVisionPass(on: enhanced, stage: .visionContrast, regionOffset: .zero, regionScale: CGSize(width: 1, height: 1))
                collected.append(contentsOf: stage3)
            }
        }

        // Stage 4: 2x Lanczos upscale for small images or tiny QR modules.
        if (collected.isEmpty || deep) && max(imgW, imgH) <= 2200 {
            if let upscaled = makeUpscaledCGImage(from: uprightImage, scale: 2.0) {
                let stage4 = try runVisionPass(on: upscaled, stage: .visionUpscaled, regionOffset: .zero, regionScale: CGSize(width: 1, height: 1))
                collected.append(contentsOf: stage4)
            }
        }

        // Stage 5: Overlapping 2x2 tiles + center 60% ROI crop (catches tiny QR codes on full-screen iPhone/iPad captures).
        if collected.isEmpty || deep {
            let tiled = try runTiledPass(on: uprightImage)
            collected.append(contentsOf: tiled)
        }

        let deduplicated = deduplicateAndSort(collected)
        let elapsedMs = (CFAbsoluteTimeGetCurrent() - startTime) * 1000.0
        return QRScanBatch(
            detections: deduplicated,
            elapsedMs: elapsedMs,
            imageWidth: imgW,
            imageHeight: imgH
        )
    }

    // MARK: Vision Pass Execution

    private func runVisionPass(
        on cgImage: CGImage,
        stage: QRDecodeStage,
        regionOffset: CGPoint,
        regionScale: CGSize
    ) throws -> [QRDetectionResult] {
        let request = VNDetectBarcodesRequest()
        request.symbologies = [.qr, .microQR]

        let handler = VNImageRequestHandler(cgImage: cgImage, orientation: .up, options: [:])
        do {
            try handler.perform([request])
        } catch {
            throw QRVisionDecoderError.visionFailed(error.localizedDescription)
        }

        guard let observations = request.results, !observations.isEmpty else {
            return []
        }

        var results: [QRDetectionResult] = []
        results.reserveCapacity(observations.count)

        for obs in observations {
            guard let payload = obs.payloadStringValue, !payload.isEmpty else {
                continue
            }

            let localBox = NormalizedRect.fromVisionBoundingBox(obs.boundingBox)
            let mappedBox = NormalizedRect(
                x: Double(regionOffset.x) + localBox.x * Double(regionScale.width),
                y: Double(regionOffset.y) + localBox.y * Double(regionScale.height),
                width: localBox.width * Double(regionScale.width),
                height: localBox.height * Double(regionScale.height)
            )

            let visionCorners: [CGPoint] = [
                obs.topLeft,
                obs.topRight,
                obs.bottomRight,
                obs.bottomLeft
            ]
            let mappedCorners = visionCorners.map { pt -> NormalizedPoint in
                let topLeftX = Double(pt.x)
                let topLeftY = Double(1.0 - pt.y)
                return NormalizedPoint(
                    x: Double(regionOffset.x) + topLeftX * Double(regionScale.width),
                    y: Double(regionOffset.y) + topLeftY * Double(regionScale.height)
                )
            }

            let symbologyName: String
            switch obs.symbology {
            case .microQR:
                symbologyName = "MicroQR"
            default:
                symbologyName = "QR"
            }

            results.append(
                QRDetectionResult(
                    rawText: payload,
                    symbology: symbologyName,
                    boundingBox: mappedBox,
                    corners: mappedCorners,
                    confidence: obs.confidence,
                    stage: stage
                )
            )
        }

        return results
    }

    private func runTiledPass(on cgImage: CGImage) throws -> [QRDetectionResult] {
        let width = CGFloat(cgImage.width)
        let height = CGFloat(cgImage.height)
        guard width >= 160, height >= 160 else { return [] }

        // Overlapping 2x2 grid (15% overlap) plus a central 60% ROI crop.
        let overlap: CGFloat = 0.15
        let halfW = 0.5 + overlap / 2.0
        let halfH = 0.5 + overlap / 2.0

        let normalizedTiles: [CGRect] = [
            CGRect(x: 0.20, y: 0.20, width: 0.60, height: 0.60), // Center priority ROI
            CGRect(x: 0.0, y: 0.0, width: halfW, height: halfH),
            CGRect(x: 1.0 - halfW, y: 0.0, width: halfW, height: halfH),
            CGRect(x: 0.0, y: 1.0 - halfH, width: halfW, height: halfH),
            CGRect(x: 1.0 - halfW, y: 1.0 - halfH, width: halfW, height: halfH)
        ]

        var allDetections: [QRDetectionResult] = []
        for normRect in normalizedTiles {
            let pixelRect = CGRect(
                x: floor(normRect.origin.x * width),
                y: floor(normRect.origin.y * height),
                width: floor(normRect.size.width * width),
                height: floor(normRect.size.height * height)
            ).intersection(CGRect(x: 0, y: 0, width: width, height: height))

            guard pixelRect.width >= 64, pixelRect.height >= 64,
                  let cropped = cgImage.cropping(to: pixelRect) else {
                continue
            }

            let targetCrop = makeUpscaledCGImage(from: cropped, scale: 1.75) ?? cropped
            let offset = CGPoint(x: pixelRect.origin.x / width, y: pixelRect.origin.y / height)
            let scale = CGSize(width: pixelRect.size.width / width, height: pixelRect.size.height / height)

            let directHits = try runVisionPass(on: targetCrop, stage: .visionTiled, regionOffset: offset, regionScale: scale)
            allDetections.append(contentsOf: directHits)

            if directHits.isEmpty, let invertedCrop = makeInvertedCGImage(from: targetCrop) {
                let invHits = try runVisionPass(on: invertedCrop, stage: .visionTiled, regionOffset: offset, regionScale: scale)
                allDetections.append(contentsOf: invHits)
            }
        }
        return allDetections
    }

    // MARK: CoreImage Preprocessing Helpers

    private func normalizeOrientationIfNeeded(cgImage: CGImage, orientation: CGImagePropertyOrientation) -> CGImage {
        guard orientation != .up else { return cgImage }
        let ciImage = CIImage(cgImage: cgImage).oriented(orientation)
        let extent = ciImage.extent
        let translated = ciImage.transformed(by: CGAffineTransform(translationX: -extent.origin.x, y: -extent.origin.y))
        return ciContext.createCGImage(translated, from: CGRect(origin: .zero, size: extent.size)) ?? cgImage
    }

    private func makeInvertedCGImage(from cgImage: CGImage) -> CGImage? {
        let input = CIImage(cgImage: cgImage)
        guard let filter = CIFilter(name: "CIColorInvert") else { return nil }
        filter.setValue(input, forKey: kCIInputImageKey)
        guard let output = filter.outputImage else { return nil }
        return ciContext.createCGImage(output, from: input.extent)
    }

    private func makeContrastEnhancedCGImage(from cgImage: CGImage) -> CGImage? {
        let input = CIImage(cgImage: cgImage)
        guard let controls = CIFilter(name: "CIColorControls") else { return nil }
        controls.setValue(input, forKey: kCIInputImageKey)
        controls.setValue(0.0, forKey: kCIInputSaturationKey)
        controls.setValue(1.65, forKey: kCIInputContrastKey)
        controls.setValue(0.02, forKey: kCIInputBrightnessKey)

        guard let contrasted = controls.outputImage else { return nil }
        if let sharpen = CIFilter(name: "CIUnsharpMask") {
            sharpen.setValue(contrasted, forKey: kCIInputImageKey)
            sharpen.setValue(2.0, forKey: kCIInputRadiusKey)
            sharpen.setValue(0.8, forKey: kCIInputIntensityKey)
            if let sharpened = sharpen.outputImage {
                return ciContext.createCGImage(sharpened, from: input.extent)
            }
        }
        return ciContext.createCGImage(contrasted, from: input.extent)
    }

    private func makeUpscaledCGImage(from cgImage: CGImage, scale: CGFloat) -> CGImage? {
        let input = CIImage(cgImage: cgImage)
        guard let filter = CIFilter(name: "CILanczosScaleTransform") else { return nil }
        filter.setValue(input, forKey: kCIInputImageKey)
        filter.setValue(scale, forKey: kCIInputScaleKey)
        filter.setValue(1.0, forKey: kCIInputAspectRatioKey)
        guard let output = filter.outputImage else { return nil }
        return ciContext.createCGImage(output, from: output.extent)
    }

    // MARK: Deduplication & Ordering

    private func deduplicateAndSort(_ detections: [QRDetectionResult]) -> [QRDetectionResult] {
        var unique: [QRDetectionResult] = []
        for candidate in detections {
            if let existingIndex = unique.firstIndex(where: { existing in
                existing.rawText == candidate.rawText &&
                (existing.boundingBox.iou(with: candidate.boundingBox) > 0.45 ||
                 centerDistance(existing.boundingBox, candidate.boundingBox) < 0.08)
            }) {
                if candidate.confidence > unique[existingIndex].confidence {
                    unique[existingIndex] = candidate
                }
            } else {
                unique.append(candidate)
            }
        }

        // Order closest to the center of the screen first (natural reading focus on mobile).
        return unique.sorted { lhs, rhs in
            let dL = distanceFromCenter(lhs.boundingBox)
            let dR = distanceFromCenter(rhs.boundingBox)
            if abs(dL - dR) > 0.02 {
                return dL < dR
            }
            return lhs.confidence > rhs.confidence
        }
    }

    private func distanceFromCenter(_ rect: NormalizedRect) -> Double {
        let cx = rect.x + rect.width * 0.5
        let cy = rect.y + rect.height * 0.5
        return hypot(cx - 0.5, cy - 0.5)
    }

    private func centerDistance(_ a: NormalizedRect, _ b: NormalizedRect) -> Double {
        let ax = a.x + a.width * 0.5
        let ay = a.y + a.height * 0.5
        let bx = b.x + b.width * 0.5
        let by = b.y + b.height * 0.5
        return hypot(ax - bx, ay - by)
    }
}

// MARK: - UIImage.Orientation Bridge

private extension CGImagePropertyOrientation {
    init(_ uiOrientation: UIImage.Orientation) {
        switch uiOrientation {
        case .up: self = .up
        case .upMirrored: self = .upMirrored
        case .down: self = .down
        case .downMirrored: self = .downMirrored
        case .left: self = .left
        case .leftMirrored: self = .leftMirrored
        case .right: self = .right
        case .rightMirrored: self = .rightMirrored
        @unknown default: self = .up
        }
    }
}
