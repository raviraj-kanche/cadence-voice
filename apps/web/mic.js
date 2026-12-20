class FishMic extends AudioWorkletProcessor {
  constructor() {
    super()
    this.reset(0)
    this.port.onmessage = e => this.reset(e.data)
  }
  reset(sequence) {
    this.sequence = sequence
    this.energy = this.samples = this.loud = this.quiet = 0
    this.floor = .003
    this.voice = false
    this.block = new Int16Array(5360)
    this.offset = 0
  }
  process(inputs) {
    const samples = inputs[0][0]
    if (!samples) return true
    for (const value of samples) {
      // 20 ms energy windows drive reversible ducking only. Fish owns turns.
      this.energy += value * value
      if (++this.samples === 320) {
        const rms = Math.sqrt(this.energy / 320)
        this.energy = this.samples = 0
        const high = rms > Math.max(.014, this.floor * 3)
        if (!high) this.floor += .04 * (rms - this.floor)
        this.loud = high ? this.loud + 1 : 0
        this.quiet = high ? 0 : this.quiet + 1
        if ((!this.voice && this.loud >= 4) || (this.voice && this.quiet >= 7)) {
          this.voice = !this.voice
          this.port.postMessage({sequence:this.sequence, voice:this.voice})
        }
      }
      this.block[this.offset++] = Math.round(Math.max(-1, Math.min(1, value)) * 32767)
      if (this.offset === this.block.length) {
        this.port.postMessage({sequence:this.sequence, pcm:this.block.buffer}, [this.block.buffer])
        this.block = new Int16Array(5120)
        this.offset = 0
      }
    }
    return true
  }
}
registerProcessor('fish-mic', FishMic)
