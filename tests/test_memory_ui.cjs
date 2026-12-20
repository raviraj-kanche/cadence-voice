// Exercise the browser memory controls without loading models or making requests.
const fs = require('node:fs')
const assert = require('node:assert/strict')
const script = fs.readFileSync(require.resolve('../apps/web/index.html'), 'utf8').match(/<script>([\s\S]+?)<\/script>/)[1]
new Function(script)
function element() {
  return {children: [], value: '', append(...nodes) { this.children.push(...nodes) },
    replaceChildren() { this.children = [] }}
}
const elements = {notesList: element(), noteFilter: element(), searchNotes: element(), eraseNotes: element()}
const notes = [
  {id: 1, kind: 'fact', category: 'preference', text: 'Coffee'},
  {id: -1, kind: 'pending', category: 'preference', current: 'Coffee', text: 'Tea'},
  {id: -2, kind: 'pending', category: 'identity', text: 'Jo'}
]
let action
const render = new Function('$','notes','document','manage','confirm','prompt','audio',
  script.slice(script.indexOf('function showNotes'), script.indexOf('async function manage')) + '\nshowNotes()')
function section(value, busy = false) {
  elements.noteFilter.value = value
  render(key => elements[key], notes, {createElement: element}, (...args) => action = args,
    () => true, () => 'New', busy)
  const list = elements.notesList.children
  assert.equal(list.length, 1)
  return list[0].children
}
function click(row, label) {
  row.find(button => button.textContent === label).onclick()
}
const saved = section('saved')
assert.equal(saved[0].children[1].textContent, 'Coffee')
click(saved, 'Pin')
assert.deepEqual(action, ['pin', 1])
const review = section('pending')
assert.equal(review[0].children[2].textContent, 'Current · Coffee')
click(review, 'Edit and Confirm')
assert.deepEqual(action, ['confirm', -1, 'New'])
click(review, 'Dismiss')
assert.deepEqual(action, ['dismiss_candidate', -1])
click(section('identity'), 'Confirm')
assert.deepEqual(action, ['confirm', -2, 'Jo'])
assert.ok(section('identity', true).slice(1).every(button => button.disabled))
console.log('Browser memory sections, actions and call lock passed.')
notes.push({id: 4, kind:'summary', title:'Ocean Currents and Tides', text:'A conversation about waves.'})
elements.searchNotes.value = 'currents'
const titled = section('saved')[0].children
assert.equal(titled[0].textContent, notes.at(-1).title)
assert.equal(titled.at(-1).textContent, notes.at(-1).text)
