// Lays translated paragraphs out on transparent pages. Everything it needs is in data.json:
// Python decides where text may stand, this file finds the largest size that fits there.
#let data = json("data.json")
#set page(margin: 0pt, fill: none)
#set text(top-edge: 0.88em, bottom-edge: -0.12em, fallback: false, lang: data.lang, region: data.region)

// The share of a line that may stay empty before its words are no longer stretched over it.
#let loose = 0.08

#let token(item, size, leading, unit) = {
  if "gap" in item { return h(item.gap * size, weak: true) }
  if "room" in item { return box(width: item.room, height: size) }
  if "break" in item { return linebreak() }
  if "object" in item {
    let scale = size / item.size
    let (width, depth) = (item.width * scale, item.depth * scale)
    let height = item.height * scale - depth
    // A high formula reaches into the white between the lines before it moves them apart.
    // What the line below may take of it, and what the line above, is no more than all of it.
    let over = calc.max(calc.min(height, 0.88 * size), height - 0.65 * leading)
    let under = calc.max(calc.min(depth, 0.12 * size), depth - 0.35 * leading)
    // The link is only a tracer: the writer finds the rectangle and prints the object there.
    let object = link(item.tracer, box(width: width, height: height + depth))
    return box(width: width, height: over + under, baseline: under, place(dy: over - height, object))
  }
  let body = item.text
  let look = (:)
  if "bold" in item { look.weight = if item.bold { "bold" } else { "regular" } }
  if "italic" in item { look.style = if item.italic { "italic" } else { "normal" } }
  if "bold" in item or "italic" in item {
    let bold = item.at("bold", default: unit.weight == "bold")
    let italic = item.at("italic", default: unit.style == "italic")
    // The face that stands in for an italic has no bold: then the weight is the one to keep.
    look.font = if italic and not bold { unit.italic-font } else { unit.upright-font }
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
    // Where a line has few gaps, as before a long address, its letters move apart a little, too.
    justification-limits: (tracking: (min: 0em, max: 0.03em)),
    first-line-indent: (amount: calc.max(indent, 0pt), all: true),
    hanging-indent: calc.max(-unit.indent * 1pt, 0pt),
  )
  let side = if unit.align == "justify" { left } else if unit.align == "left" { left } else if unit.align == "right" { right } else { center }
  block(width: width, align(side, par({
    for item in tokens {
      if item.at("joined", default: false) { sym.wj }
      token(item, size, calc.max(pitch - size, 0pt), unit)
    }
    if not last and unit.align == "justify" { linebreak(justify: true) }
  })))
}

#let opens(token) = token.at("text", default: "").contains(regex("[(\\[{（［｛《「『【“‘]$"))

// Ends a line early if a long formula follows that has no room there: stretched to the edge,
// its words would fall apart. The lines stay as many. Also tells whether the last line is short.
#let loosen(unit, size, pitch, width, tokens, first) = {
  if unit.align != "justify" { return (tokens: tokens, short: false) }
  // Counts lines, so every formula is as high as a letter here.
  let flat(item) = if "object" in item { item + (height: item.size, depth: 0.12 * item.size) } else { item }
  let high(tokens, last: true) = measure(layout(unit, size, pitch, width, tokens.map(flat), first: first, last: last), width: width).height
  let more(tokens, than) = high(tokens) > high(than) + 0.5 * pitch
  // A line that is full only if its spaces shrink is one more line without that.
  let full(tokens) = high(tokens) > high(tokens, last: false) + 0.5 * pitch
  let short(tokens) = not more(tokens + ((room: loose * width),), tokens) and not full(tokens)
  let kept = ()
  for (index, item) in tokens.enumerate() {
    if "object" in item {
      // What cannot be parted from the formula: a bracket or unit before it, a comma after it.
      let start = kept.len()
      while start > 0 and (
        opens(kept.at(start - 1)) or (..kept, item).at(start).at("joined", default: false)
      ) { start -= 1 }
      let stop = index + 1
      while stop < tokens.len() and "text" in tokens.at(stop) and tokens.at(stop).at("sticks", default: false) { stop += 1 }
      let (before, along) = (kept.slice(0, start), kept.slice(start))
      if start > 0 and more(before + along + tokens.slice(index, stop), before) and short(before) {
        kept = before + (("break": true),) + along
      }
    }
    kept.push(item)
  }
  if more(kept, tokens) { kept = tokens }
  (tokens: kept, short: short(kept))
}

// How many tokens the first frame can hold.
#let fill(unit, size, pitch, frame, tokens, first) = {
  let fits(count, last) = {
    let body = layout(unit, size, pitch, frame.width * 1pt, tokens.slice(0, count), last: last, first: first)
    measure(body, width: frame.width * 1pt).height <= (frame.height + frame.at("over", default: 0)) * 1pt + 0.2pt
  }
  if fits(tokens.len(), true) { return tokens.len() }
  let (low, high) = (0, tokens.len())
  while high - low > 1 {
    let middle = calc.quo(low + high, 2)
    if fits(middle, false) { low = middle } else { high = middle }
  }
  // A comma may not begin the next frame: it takes the word or formula before it along. Nor may
  // a bracket that opens be the last thing in this one.
  while low > 1 and (tokens.at(low).at("sticks", default: false) or opens(tokens.at(low - 1))) { low -= 1 }
  low
}

// The slice of text each frame of one group takes, and whether everything found a place.
#let share-group(unit, group, size, pitch, evenly) = {
  let (rest, parts) = (group.tokens, ())
  let frames = unit.frames.slice(group.start, group.start + group.count)
  if evenly {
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
    if unit.even and count == rest.len() and index + 1 < frames.len() {
      // Never leave the place on the next page empty: the last line goes there.
      let (whole, short) = (pitch.pt(), frame)
      let used = measure(layout(unit, size, pitch, frame.width * 1pt, rest, first: group.start + index == 0), width: frame.width * 1pt).height.pt()
      if used > 1.5 * whole {
        short.height = used - 0.5 * whole
        count = fill(unit, size, pitch, short, rest, group.start + index == 0)
      }
    }
    parts.push(rest.slice(0, count))
    rest = rest.slice(count)
  }
  // Even shares may leave too much for the last page: then the first ones take what they can.
  if evenly and rest.len() > 0 { return share-group(unit, group, size, pitch, false) }
  (parts: parts, done: rest.len() == 0)
}

#let share(unit, size, pitch) = {
  let (parts, last, done) = ((), (), true)
  for group in unit.groups {
    let found = share-group(unit, group, size, pitch, unit.even)
    for (index, part) in found.parts.enumerate() {
      parts.push(part)
      last.push(found.parts.slice(index + 1).all(part => part.len() == 0))
    }
    done = done and found.done
  }
  (parts: parts, last: last, done: done)
}

// The unit without the white below the original.
#let within(unit) = {
  unit.frames = unit.frames.map(frame => frame + (height: calc.min(frame.height, frame.own)))
  unit
}

// The widest pitch at which a translation, if it is shorter, fills the place of the original.
#let widen(unit, size, pitch) = {
  let (own, wide) = (within(unit), unit.wide * size)
  while wide > pitch and not share(own, size, wide).done { wide -= 0.03 * size }
  calc.max(wide, pitch)
}

#let fit(unit) = {
  let (size, pitch) = (unit.size * 1pt, unit.pitch * 1pt)
  if "fixed" in unit {
    // A size found for its neighbours can break the lines so that a high formula has no room.
    let fixed = (size: unit.fixed.size * 1pt, pitch: unit.fixed.pitch * 1pt)
    let own = if unit.fixed.within { within(unit) } else { unit }
    if share(own, ..fixed.values()).done { return (..fixed, done: true, unit: own) }
  }
  // White space first, then tighter lines, and only then smaller letters.
  let tight = calc.min(pitch / size, data.tight)
  while pitch > size * tight and not share(unit, size, pitch).done { pitch = calc.max(pitch - 0.04 * size, size * tight) }
  while size > unit.least * 1pt and not share(unit, size, pitch).done {
    size = calc.max(size * 0.97, unit.least * 1pt)
    pitch = size * tight
  }
  (size: size, pitch: pitch, done: share(unit, size, pitch).done, unit: unit)
}

// The text of one frame as it is printed.
#let set-frame(unit, index, size, pitch, part, last) = {
  let (first, width) = (index == 0, unit.frames.at(index).width * 1pt)
  let (tokens, short) = loosen(unit, size, pitch, width, part, first)
  layout(unit, size, pitch, width, tokens, last: last or short, first: first)
}

// How high the text of every frame is at the pitch that was found, and at those to try.
#let heights(unit, result) = {
  let (parts, last) = share(result.unit, result.size, result.pitch)
  range(unit.frames.len()).map(index => {
    (result.pitch, ..unit.tries.map(pitch => pitch * 1pt)).map(pitch => {
      if parts.at(index).len() == 0 { return 0 }
      let body = set-frame(unit, index, result.size, pitch, parts.at(index), last.at(index))
      measure(body, width: unit.frames.at(index).width * 1pt).height.pt()
    })
  })
}

#if data.measure {
  context for unit in data.units {
    let result = fit(unit)
    let more = if "tries" in unit {
      (heights: heights(unit, result))
    } else {
      (widest: widen(unit, result.size, result.pitch).pt())
    }
    [#metadata((
      id: unit.id,
      size: result.size.pt(),
      pitch: result.pitch.pt(),
      done: result.done,
      ..more,
    )) <fit>]
  }
} else {
  for (number, page) in data.pages.enumerate() {
    std.page(width: page.width * 1pt, height: page.height * 1pt, context {
      for unit in data.units {
        if unit.frames.all(frame => frame.page != number) { continue }
        let result = fit(unit)
        let (parts, last) = share(result.unit, result.size, result.pitch)
        for (index, frame) in unit.frames.enumerate() {
          if frame.page != number or parts.at(index).len() == 0 { continue }
          let pitch = if "pitch" in frame { frame.pitch * 1pt } else { result.pitch }
          let body = set-frame(unit, index, result.size, pitch, parts.at(index), last.at(index))
          // What a high formula needs more than the frame has, it takes above the first line.
          let more = measure(body, width: frame.width * 1pt).height - frame.height * 1pt
          let up = calc.clamp(more.pt(), 0, frame.at("over", default: 0)) * 1pt
          place(top + left, dx: frame.x * 1pt, dy: frame.baseline * 1pt - 0.88 * result.size - up, body)
        }
      }
    })
  }
}
