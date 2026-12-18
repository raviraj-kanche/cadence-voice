@preconcurrency import AVFoundation
import CoreAudio
import Foundation

struct Failure: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

struct Device: Identifiable, Sendable {
    let id: UInt32
    let name: String
    static func list(input: Bool) -> [Device] {
        var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices,
            mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        let system = AudioObjectID(kAudioObjectSystemObject)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(system, &address, 0, nil, &size) == noErr else { return [] }
        var ids = [AudioDeviceID](repeating: 0, count: Int(size)/4)
        guard AudioObjectGetPropertyData(system, &address, 0, nil, &size, &ids) == noErr else { return [] }
        return ids.compactMap { id in
            address.mSelector = kAudioDevicePropertyStreams
            address.mScope = input ? kAudioObjectPropertyScopeInput : kAudioObjectPropertyScopeOutput
            guard AudioObjectGetPropertyDataSize(id, &address, 0, nil, &size) == noErr, size > 0 else { return nil }
            address.mSelector = kAudioObjectPropertyName
            address.mScope = kAudioObjectPropertyScopeGlobal
            var name: Unmanaged<CFString>?
            size = UInt32(MemoryLayout.size(ofValue: name))
            guard AudioObjectGetPropertyData(id, &address, 0, nil, &size, &name) == noErr,
                  let name else { return nil }
            return Device(id: id, name: name.takeRetainedValue() as String)
        }
    }
}

// One instance per microphone tap. Only the serial tap callback uses the converter.
// Mute and reset cross the UI/audio boundary through the lock.
final class Capture: @unchecked Sendable {
    private let lock = NSLock()
    private var muted = false
    private var samples: [Int16] = []
    private var first = true
    private var floor: Float = 0.003
    private var energy: Float = 0
    private var count = 0, loud = 0, quiet = 0
    private var speaking = false
    private let converter: AVAudioConverter
    private let target = AVAudioFormat(standardFormatWithSampleRate: 16000, channels: 1)!
    private let emit: @Sendable (Data?, Float, Bool) -> Void

    init(format: AVAudioFormat, emit: @escaping @Sendable (Data?, Float, Bool) -> Void) throws {
        guard let converter = AVAudioConverter(from: format, to: target) else {
            throw Failure("Cannot convert this microphone to 16 kHz.")
        }
        self.converter = converter
        self.emit = emit
    }

    func mute(_ value: Bool) { lock.withLock { muted = value } }
    func reset() {
        lock.withLock {
            samples.removeAll(keepingCapacity: true)
            first = true
            energy = 0
            count = 0
            loud = 0
            quiet = 0
            speaking = false
            floor = 0.003
        }
    }

    func accept(_ buffer: AVAudioPCMBuffer) {
        let capacity = AVAudioFrameCount(ceil(Double(buffer.frameLength)*16000/buffer.format.sampleRate)) + 64
        guard let result = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: capacity) else { return }
        var sent = false
        var error: NSError?
        let status = converter.convert(to: result, error: &error) { _, state in
            if sent { state.pointee = .noDataNow; return nil }
            sent = true
            state.pointee = .haveData
            return buffer
        }
        guard status != .error, let channel = result.floatChannelData else {
            emit(nil, -1, false)
            return
        }
        lock.withLock {
            for i in 0..<Int(result.frameLength) {
                let x = muted ? 0 : min(1, max(-1, channel[0][i]))
                energy += x*x
                count += 1
                if count == 320 {
                    let rms = sqrt(energy/320)
                    let high = rms > max(0.014, floor*3)
                    if !high { floor += 0.04*(rms-floor) }
                    loud = high ? loud+1 : 0
                    quiet = high ? 0 : quiet+1
                    if loud >= 4 { speaking = true }
                    if quiet >= 7 { speaking = false }
                    emit(nil, rms, speaking)
                    count = 0
                    energy = 0
                }
                samples.append(Int16((x*32767).rounded()))
                if samples.count == (first ? 5360 : 5120) {
                    emit(samples.withUnsafeBytes { Data($0) }, 0, speaking)
                    samples.removeAll(keepingCapacity: true)
                    first = false
                }
            }
        }
    }
}

// Keep the converter's filter history and fractional position across Fish packets.
// Conversion happens before scheduling, outside the voice processor's render thread.
@MainActor
final class PlaybackStream {
    let input = AVAudioFormat(standardFormatWithSampleRate: 44_100, channels: 1)!
    let output: AVAudioFormat
    private let converter: AVAudioConverter?

    init(rate: Double) throws {
        guard rate > 0, let target = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 1)
        else { throw Failure("Speaker format unavailable.") }
        output = target
        if rate == input.sampleRate { converter = nil; return }
        guard let resampler = AVAudioConverter(from: input, to: target) else {
            throw Failure("Cannot convert speech to the speaker sample rate.")
        }
        resampler.primeMethod = .none
        converter = resampler
    }

    func reset() { converter?.reset() }

    func convert(_ data: Data) throws -> AVAudioPCMBuffer {
        guard let source = DuplexAudio.pcm(data, format: input) else { throw Failure("Invalid speech packet.") }
        guard let converter else { return source }
        let count = ceil(Double(source.frameLength) * output.sampleRate / input.sampleRate) + 256
        guard let result = AVAudioPCMBuffer(pcmFormat: output, frameCapacity: AVAudioFrameCount(count))
        else { throw Failure("Unable to allocate playback buffer.") }
        var supplied = false
        var error: NSError?
        let status = converter.convert(to: result, error: &error) { _, state in
            if supplied { state.pointee = .noDataNow; return nil }
            supplied = true
            state.pointee = .haveData
            return source
        }
        guard status != .error, result.frameLength > 0 else { throw Failure("Speech conversion failed.") }
        return result
    }
}

@MainActor
final class DuplexAudio {
    let engine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private let acknowledgment = AVAudioPlayerNode()
    private var speechStream: PlaybackStream?
    private var ackStream: PlaybackStream?
    private var echoEnabled = false
    private(set) var capture: Capture?
    private var generation = 0
    private var installed = false
    private var recovery: Task<Void, Never>?
    private var talking = false
    private var observer: NSObjectProtocol?

    func start(input: Int, output: Int, echo: Bool,
               changed: @escaping @MainActor @Sendable () -> Void,
               receive: @escaping @MainActor @Sendable (Data?, Float, Bool) -> Void,
               meter: @escaping @MainActor @Sendable (Float) -> Void) throws {
        let mic = engine.inputNode
        let speaker = engine.outputNode
        if echo { try mic.setVoiceProcessingEnabled(true) }
        for (node, device) in [(mic as AVAudioIONode, input), (speaker as AVAudioIONode, output)] where device != 0 {
            guard let unit = node.audioUnit else { throw Failure("Audio device is unavailable.") }
            var id = UInt32(device)
            guard AudioUnitSetProperty(unit, kAudioOutputUnitProperty_CurrentDevice, kAudioUnitScope_Global,
                                       0, &id, 4) == noErr else {
                throw Failure("Cannot use the selected device. Try System Default.")
            }
        }
        // VoiceProcessingIO exposes a multichannel aggregate device on macOS.
        // Set its client buses to the same format, leaving hardware rates alone.
        if echo {
            guard let unit = mic.audioUnit,
                  let voice = AVAudioFormat(standardFormatWithSampleRate: mic.inputFormat(forBus: 0).sampleRate, channels: 1)
            else { throw Failure("Voice processing is unavailable for this microphone.") }
            var stream = voice.streamDescription.pointee
            let status = AudioUnitSetProperty(unit, kAudioUnitProperty_StreamFormat,
                                              kAudioUnitScope_Output, 1, &stream,
                                              UInt32(MemoryLayout.size(ofValue: stream)))
            guard status == noErr else {
                throw Failure("Cannot configure the microphone for echo cancellation (\(status)). Try System Default for both devices.")
            }
            engine.connect(engine.mainMixerNode, to: speaker, format: voice)
        }
        let source = mic.outputFormat(forBus: 0)
        guard source.sampleRate > 0, source.channelCount > 0 else { throw Failure("No microphone available.") }
        let tap = try Capture(format: source) { data, rms, active in
            Task { @MainActor in receive(data, rms, active) }
        }
        capture = tap
        echoEnabled = echo
        let rate = speaker.inputFormat(forBus: 0).sampleRate
        let speech = try PlaybackStream(rate: rate)
        speechStream = speech
        ackStream = try PlaybackStream(rate: rate)
        engine.attach(player)
        engine.attach(acknowledgment)
        engine.connect(player, to: engine.mainMixerNode, format: speech.output)
        engine.connect(acknowledgment, to: engine.mainMixerNode, format: speech.output)
        mic.installTap(onBus: 0, bufferSize: 960, format: source, block: Self.inputBlock(tap))
        engine.mainMixerNode.installTap(onBus: 0, bufferSize: 1024, format: nil, block: Self.outputBlock(meter))
        installed = true
        engine.prepare()
        do { try engine.start() }
        catch where (error as NSError).code == -10875 {
            throw Failure("The microphone and speakers could not start together. Choose System Default for both in Settings → Audio and try again.")
        }
        observer = NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange,
            object: engine, queue: .main) { _ in Task { @MainActor in changed() } }
    }

    nonisolated static func inputBlock(_ capture: Capture) -> AVAudioNodeTapBlock {
        { buffer, _ in capture.accept(buffer) }
    }

    nonisolated static func outputBlock(_ meter: @escaping @MainActor @Sendable (Float) -> Void) -> AVAudioNodeTapBlock {
        { buffer, _ in
            guard let x = buffer.floatChannelData?[0], buffer.frameLength > 0 else { return }
            var power: Float = 0
            for i in 0..<Int(buffer.frameLength) { power += x[i]*x[i] }
            let rms = sqrt(power/Float(buffer.frameLength))
            Task { @MainActor in meter(rms) }
        }
    }

    func duck(_ active: Bool) {
        guard active != talking else { return }
        talking = active
        if active { stopAcknowledgment() }
        // Residual speaker sound can trip the local energy threshold every few
        // syllables. With voice processing, rely on Fish's confirmed interrupt.
        guard !echoEnabled else { return }
        recovery?.cancel()
        player.volume = active ? 0.23 : 1
        if active {
            recovery = Task { [weak self] in
                try? await Task.sleep(for: .milliseconds(650))
                if !Task.isCancelled { self?.player.volume = 1 }
            }
        }
    }

    static func pcm(_ bytes: Data, format: AVAudioFormat) -> AVAudioPCMBuffer? {
        guard bytes.count > 0, bytes.count.isMultiple(of: 2),
              let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: UInt32(bytes.count/2)),
              let x = buffer.floatChannelData?[0] else { return nil }
        buffer.frameLength = buffer.frameCapacity
        bytes.withUnsafeBytes { raw in
            for i in 0..<Int(buffer.frameLength) {
                x[i] = Float(raw.loadUnaligned(fromByteOffset: 2*i, as: Int16.self))/32768
            }
        }
        return buffer
    }

    func play(_ data: Data, ack: Bool, completion: @escaping @MainActor @Sendable () -> Void) throws {
        guard engine.isRunning, let stream = ack ? ackStream : speechStream else {
            throw Failure("Playback stopped. Check your audio output.")
        }
        let node = ack ? acknowledgment : player
        stopAcknowledgment()
        if ack { stream.reset() }
        let buffer = try stream.convert(data)
        let ticket = generation
        node.scheduleBuffer(buffer, completionCallbackType: .dataPlayedBack) { @Sendable [weak self] _ in
            Task { @MainActor in
                if self?.generation == ticket { completion() }
            }
        }
        if !node.isPlaying { node.play() }
    }

    func stopAcknowledgment() {
        if acknowledgment.isPlaying { acknowledgment.stop() }
    }

    func flush() {
        generation += 1
        guard player.engine != nil else { return }
        player.stop()
        speechStream?.reset()
        stopAcknowledgment()
        recovery?.cancel()
        talking = false
        player.volume = 1
    }

    func stop() {
        if let observer { NotificationCenter.default.removeObserver(observer) }
        observer = nil
        if installed {
            engine.inputNode.removeTap(onBus: 0)
            engine.mainMixerNode.removeTap(onBus: 0)
            installed = false
            flush()
        }
        engine.stop()
        capture = nil
    }
}
