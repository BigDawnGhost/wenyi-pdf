// Lays translated paragraphs out on transparent pages. Everything it needs is in data.json:
// Python decides where text may stand, this file finds the largest size that fits there.
#let data = json("data.json")
#set page(margin: 0pt, fill: none)
#set text(top-edge: 0.88em, bottom-edge: -0.12em, fallback: false, lang: data.lang, region: data.region)

#let token(item, size, unit) = {
  if "gap" in item { return h(item.gap * size, weak: true) }
  if "object" in item {
    let scale = size / (item.size * 1pt)
    // The link is only a tracer: the writer finds the rectangle and prints the object there.
    return link(item.tracer, box(
      width: item.width * scale * 1pt,
      height: item.height * scale * 1pt,
      baseline: item.depth * scale * 1pt,
    ))
  }
  let body = item.text
  let look = (:)
  if "bold" in item { look.weight = if item.bold { "bold" } else { "regular" } }
  if "italic" in item {
    look.style = if item.italic { "italic" } else { "normal" }
    look.font = if item.italic { unit.italic-font } else { unit.upright-font }
  }
  if "color" in item { look.fill = rgb(item.color) }
  if "raised" in item {
    look.size = 0.62em
    look.baseline = if item.raised > 0 { -0.38em } else { 0.14em }
  }
  body = if look.len() > 0 { text(..look, body) } else { [#body] }
  if item.at("underline", default: false) { body = underline(offset: 0.12em, body) }
  if "tracer" in item { body = link(item.tracer, body) }
  // In a box, a note number does not get the space that parts ideographs from digits.
  if item.at("note", default: false) { box(body) } else { body }
}

#let layout(unit, size, pitch, width, tokens, last: true, first: true) = {
  set text(font: unit.font, size: size, weight: unit.weight, style: unit.style, fill: rgb(unit.color))
  let indent = if first { unit.indent * 1pt } else { 0pt }
  set par(
    leading: pitch - size,
    spacing: pitch - size,
    justify: unit.align == "justify",
    first-line-indent: (amount: calc.max(indent, 0pt), all: true),
    hanging-indent: calc.max(-unit.indent * 1pt, 0pt),
  )
  let side = if unit.align == "justify" { left } else if unit.align == "left" { left } else if unit.align == "right" { right } else { center }
  block(width: width, align(side, par({
    for item in tokens { token(item, size, unit) }
    if not last and unit.align == "justify" { linebreak(justify: true) }
  })))
}

// How many tokens the first frame can hold.
#let fill(unit, size, pitch, frame, tokens, first) = {
  let fits(count, last) = {
    let body = layout(unit, size, pitch, frame.width * 1pt, tokens.slice(0, count), last: last, first: first)
    measure(body, width: frame.width * 1pt).height <= frame.height * 1pt + 0.2pt
  }
  if fits(tokens.len(), true) { return tokens.len() }
  let (low, high) = (0, tokens.len())
  while high - low > 1 {
    let middle = calc.quo(low + high, 2)
    if fits(middle, false) { low = middle } else { high = middle }
  }
  // A comma may not begin the next frame: it takes the word or formula before it along.
  while low > 1 and tokens.at(low).at("sticks", default: false) { low -= 1 }
  low
}

// The slice of text each frame of one group takes, and whether everything found a place.
#let share-group(unit, group, size, pitch) = {
  let (rest, parts) = (group.tokens, ())
  let frames = unit.frames.slice(group.start, group.start + group.count)
  if unit.even {
    // Text that runs over a page break keeps its share on each page, so that the numbers
    // of footnotes stay on the page of their notes.
    let all = layout(unit, size, pitch, frames.first().width * 1pt, rest)
    let needed = measure(all, width: frames.first().width * 1pt).height
    let printed = frames.map(frame => frame.printed).sum() * 1pt
    if needed < printed {
      frames = frames.enumerate().map(((index, frame)) => {
        if index + 1 < frames.len() {
          let lines = calc.round(needed / printed * (frame.printed * 1pt / pitch))
          frame.height = calc.min(frame.height, (calc.max(lines, 1) * pitch).pt())
        }
        frame
      })
    }
  }
  for (index, frame) in frames.enumerate() {
    let count = fill(unit, size, pitch, frame, rest, group.start + index == 0)
    parts.push(rest.slice(0, count))
    rest = rest.slice(count)
  }
  (parts: parts, done: rest.len() == 0)
}

#let share(unit, size, pitch) = {
  let (parts, last, done) = ((), (), true)
  for group in unit.groups {
    let found = share-group(unit, group, size, pitch)
    for (index, part) in found.parts.enumerate() {
      parts.push(part)
      last.push(found.parts.slice(index + 1).all(part => part.len() == 0))
    }
    done = done and found.done
  }
  (parts: parts, last: last, done: done)
}

#let fit(unit) = {
  let (size, pitch) = (unit.size * 1pt, unit.pitch * 1pt)
  if "fixed" in unit {
    return (size: unit.fixed.size * 1pt, pitch: unit.fixed.pitch * 1pt, done: true)
  }
  // White space first, then tighter lines, and only then smaller letters.
  let tight = calc.min(pitch / size, data.tight)
  while pitch > size * tight and not share(unit, size, pitch).done { pitch = calc.max(pitch - 0.04 * size, size * tight) }
  while size > unit.least * 1pt and not share(unit, size, pitch).done {
    size = calc.max(size * 0.97, unit.least * 1pt)
    pitch = size * tight
  }
  (size: size, pitch: pitch, done: share(unit, size, pitch).done)
}

#if data.measure {
  context for unit in data.units {
    let result = fit(unit)
    [#metadata((id: unit.id, size: result.size.pt(), pitch: result.pitch.pt(), done: result.done)) <fit>]
  }
} else {
  for (number, page) in data.pages.enumerate() {
    std.page(width: page.width * 1pt, height: page.height * 1pt, context {
      for unit in data.units {
        if unit.frames.all(frame => frame.page != number) { continue }
        let result = fit(unit)
        let (parts, last) = share(unit, result.size, result.pitch)
        for (index, frame) in unit.frames.enumerate() {
          if frame.page != number or parts.at(index).len() == 0 { continue }
          place(top + left, dx: frame.x * 1pt, dy: frame.baseline * 1pt - 0.88 * result.size,
            layout(unit, result.size, result.pitch, frame.width * 1pt, parts.at(index), last: last.at(index), first: index == 0))
        }
      }
    })
  }
}
