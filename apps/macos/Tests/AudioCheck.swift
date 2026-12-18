import Foundation
@preconcurrency import AVFoundation

final class Counter: @unchecked Sendable {
    var packets = 0
    var speech = false
    var silent = false
    var expectFirst = true
    func consume(_ data: Data?, _ level: Float, _ voice: Bool) {
        precondition(level >= 0)
        if voice { speech = true }
        guard let data else { return }
        precondition(data.count == (expectFirst ? 10720 : 10240))
        expectFirst = false
        if !data.contains(where: { $0 != 0 }) { silent = true }
        packets += 1
    }
}

@main
struct AudioCheck {
    @MainActor static func main() throws {
        let rate = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 1)!
        let buffer = AVAudioPCMBuffer(pcmFormat:rate, frameCapacity:960)!
        buffer.frameLength = 960
        for i in 0..<960 { buffer.floatChannelData![0][i] = 0.25*sin(Float(i)*Float.pi/24) }
        let counter = Counter()
        let capture = try Capture(format:rate, emit:counter.consume)
        for i in 0..<90000 {
            if i == 500 { capture.mute(true) }
            if i == 600 { capture.mute(false) }
            capture.accept(buffer)
        }
        precondition(counter.packets == 5624 && counter.speech && counter.silent)
        capture.reset()
        counter.expectFirst = true
        for _ in 0..<18 { capture.accept(buffer) }
        precondition(!counter.expectFirst)
        print("30 minutes at 48 kHz passed. 5,624 full packets, mute, onset and reset verified.")
        // Exercise real Fish packet lengths including the 512-sample sentence tail.
        let sizes = [32_256, 32_768, 40_960, 49_152, 512, 32_256, 32_768, 40_960, 49_152, 16_896]
        let wave = (0..<sizes.reduce(0, +)).map { Int16(12000 * sin(Double($0) * 0.073)) }
        let streamData = wave.withUnsafeBytes { Data($0) }
        for hz in [44_100.0, 48_000, 96_000] {
            let stream = try PlaybackStream(rate: hz)
            let reference = try stream.convert(streamData)
            stream.reset()
            var offset = 0
            var position = 0
            var difference: Float = 0
            for length in sizes {
                let end = offset + length * 2
                let packet = try stream.convert(streamData.subdata(in: offset..<end))
                precondition(position + Int(packet.frameLength) <= reference.frameLength)
                for j in 0..<Int(packet.frameLength) {
                    difference = max(difference, abs(packet.floatChannelData![0][j] - reference.floatChannelData![0][position+j]))
                }
                position += Int(packet.frameLength)
                offset = end
            }
            print("Playback", hz, "frames", position, "reference", reference.frameLength, "max difference", difference)
            precondition(difference < 0.001 && position == reference.frameLength)
        }
        let output = AVAudioFormat(standardFormatWithSampleRate:44100,channels:1)!
        let samples = [Int16](repeating:8192,count:44100)
        let bytes = samples.withUnsafeBytes { Data($0) }
        let pcm = DuplexAudio.pcm(bytes,format:output)!
        precondition(pcm.frameLength == 44100 && pcm.floatChannelData![0][0] == 0.25)
        let engine = AVAudioEngine()
        let node = AVAudioPlayerNode()
        engine.attach(node)
        engine.connect(node,to:engine.mainMixerNode,format:output)
        try engine.enableManualRenderingMode(.offline,format:output,maximumFrameCount:4410)
        let result = AVAudioPCMBuffer(pcmFormat:output,frameCapacity:4410)!
        try engine.start()
        node.play()
        for _ in 0..<1800 {
            node.scheduleBuffer(pcm)
            for _ in 0..<10 {
                let status = try engine.renderOffline(4410,to:result)
                precondition(status == .success && result.frameLength == 4410)
            }
        }
        precondition(engine.manualRenderingSampleTime == 79380000)
        node.stop()
        engine.stop()
        print("30 minutes of offline 44.1 kHz playback passed.")
    }
}
