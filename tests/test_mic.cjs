// Feed 128-sample render blocks to the actual worklet without opening a microphone.
const assert = require('node:assert/strict')
const events = []
let Mic, offset = 0
global.AudioWorkletProcessor = class {
  port = {postMessage: data => events.push({...data, offset})}
}
global.registerProcessor = (name, ctor) => { Mic = ctor }
require('../apps/web/mic.js')
const mic = new Mic()
mic.port.onmessage({data:1})
function render(blocks, level) {
  const samples = new Float32Array(128).fill(level)
  for (let i = 0; i < blocks; i++) {
    offset += 128
    mic.process([[samples]])
  }
}
render(10, .06)
assert.deepEqual(events, [{sequence:1, voice:true, offset:1280}])
render(72, .001)
assert.equal(events[1].voice, false)
assert.equal(events.filter(e => e.pcm).length, 2)
assert.deepEqual(events.filter(e => e.pcm).map(e => e.pcm.byteLength), [10720, 10240])
mic.port.onmessage({data:2})
render(6, .1)
render(36, .001)
assert.equal(events.filter(e => e.voice).length, 1)
assert.equal(events.at(-1).sequence, 2)
assert.equal(events.at(-1).pcm.byteLength, 10720)
console.log('Microphone onset, release, short noise, packet sizes and reset passed')
