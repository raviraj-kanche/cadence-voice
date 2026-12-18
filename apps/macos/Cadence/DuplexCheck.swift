// Explicit hardware check. Discard every PCM packet and play silence or the local Warm reference.
import AVFoundation
import OSLog

enum DuplexCheck {
    private static let log = Logger(subsystem: "local.cadence.voice", category: "AudioCheck")

    @MainActor static func run(reference: URL? = nil) async -> String {
        let result = await check(reference)
        log.notice("\(result, privacy: .public)")
        return result
    }

    @MainActor private static func check(_ reference: URL?) async -> String {
        guard await AVCaptureDevice.requestAccess(for: .audio) else {
            return "Allow microphone access for Cadence in System Settings."
        }
        let audio = DuplexAudio()
        var packets = 0
        var changed = false
        var completed = 0
        var count = 0
        var elapsed = 0.0
        var voiceOnsets = 0
        var talking = false
        do {
            var samples = Data(count: 8820)
            if let reference {
                let file = try AVAudioFile(forReading: reference, commonFormat: .pcmFormatInt16, interleaved: false)
                guard file.length > 0, file.length <= 44100 * 15, file.processingFormat.sampleRate == 44100,
                      let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: AVAudioFrameCount(file.length))
                else { return "Invalid Warm reference." }
                try file.read(into: buffer)
                guard let channel = buffer.int16ChannelData else { return "Cannot read Warm audio." }
                samples = Data(bytes: channel[0], count: Int(buffer.frameLength) * 2)
            }
            try audio.start(input: 0, output: 0, echo: true, changed: { changed = true },
                            receive: { [weak audio] data, _, active in
                if data == nil {
                    if active && !talking { voiceOnsets += 1 }
                    talking = active
                    audio?.duck(active)
                }
                if let data {
                    guard data.count == (packets == 0 ? 10720 : 10240) else { return }
                    packets += 1
                }
            }, meter: { _ in })
            let input = audio.engine.inputNode
            let output = audio.engine.outputNode
            let mic = input.outputFormat(forBus: 0)
            let speaker = output.inputFormat(forBus: 0)
            let processing = input.isVoiceProcessingEnabled && output.isVoiceProcessingEnabled
            let start = ProcessInfo.processInfo.systemUptime
            let duration = Double(samples.count) / 88200
            let lengths = [64512, 65536, 81920, 98304, 1024]
            var offset = 0
            while offset < samples.count {
                let end = min(samples.count, offset + lengths[count % lengths.count])
                let chunk = samples.subdata(in: offset..<end)
                try audio.play(chunk, ack: false) {
                    completed += 1
                    elapsed = ProcessInfo.processInfo.systemUptime - start
                }
                count += 1
                offset = end
                if offset < samples.count { try await Task.sleep(for: .seconds(Double(chunk.count) / 176400)) }
            }
            while ProcessInfo.processInfo.systemUptime - start < duration + 1.5 {
                if completed == count && packets >= 5 { break }
                try await Task.sleep(for: .milliseconds(50))
            }
            let played = completed == count && abs(elapsed - duration) < 0.5
            audio.stop()
            let details = "\(Int(mic.sampleRate)) Hz in, \(Int(speaker.sampleRate)) Hz out, \(packets) packets, echo cancellation \(processing), playback \(completed)/\(count) in \(Int(elapsed * 1000)) ms, mic onsets \(voiceOnsets)"
            guard processing, mic.sampleRate == speaker.sampleRate, mic.channelCount == speaker.channelCount,
                  packets >= 4, played, !changed, !audio.engine.isRunning else {
                return "Audio check failed. " + details
            }
            return "Audio check passed. " + details
        } catch {
            audio.stop()
            return "Audio check failed. " + error.localizedDescription
        }
    }
}
