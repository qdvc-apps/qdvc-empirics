import Foundation

/// A conversational turn in a transcript: who (the label as written in its
/// header line) and the text they said.
public struct Turn: Equatable {
    /// The label as written ("ALICE BOB:" gives "ALICE BOB").
    public var label: String
    /// `TurnDetector.normalise(label)`.
    public var speaker: String
    /// The header line (or, for "Name: text" on one line, the name and colon).
    public var header: TextSpan
    /// What was said, trimmed of surrounding blank lines and spaces.
    public var body: TextSpan

    public init(label: String, speaker: String, header: TextSpan, body: TextSpan) {
        self.label = label
        self.speaker = speaker
        self.header = header
        self.body = body
    }
}

/// A label that looks like a speaker header, and how often it appears.
public struct SpeakerCandidate: Equatable {
    /// As first written, without the colon.
    public var label: String
    public var speaker: String
    public var count: Int
    /// Written at least once as "Name:", which makes a header likely.
    public var withColon: Bool

    public init(label: String, speaker: String, count: Int, withColon: Bool) {
        self.label = label
        self.speaker = speaker
        self.count = count
        self.withColon = withColon
    }
}

/// Finds conversational turns from simple header lines, forgiving the
/// inconsistencies of real transcripts:
///
///     Alice Bob                 a name alone on a line
///     John Smith:               …with a colon
///     ALICE BOB:                …in another case
///     John Smith                …followed by a blank line
///     JS: Well, I think…        a name and colon starting the line
///     [00:01:23] Alice Bob:     a timestamp first
///     **John Smith:**           Markdown emphasis
///     Alice Bob  0:12           a time after the name (Otter, Zoom)
///     Participant 5 (nurse):    a closing bracket
///     Tom Jones Jr.:            a suffix or initial with a full stop
///     Facilitator/Note-taker:   a slash
///
/// A header is a line of one to five words that starts with a letter, has
/// no sentence punctuation at the end, and is at most 48 characters. Labels
/// compare without case, extra spaces or the colon.
public enum TurnDetector {
    static let maxWords = 5
    static let maxLength = 48
    /// Name suffixes that end in a full stop: "Tom Jones Jr."
    static let suffixes: Set<String> = ["jr.", "sr.", "jnr.", "snr.", "phd.", "md.", "esq."]
    /// Lowercase words that can sit inside a name ("Ana de la Cruz").
    static let particles: Set<String> = ["de", "del", "della", "der", "den", "di", "da", "dos", "das", "du", "la", "le",
                                         "van", "von", "ter", "bin", "binti", "al", "el", "y", "e"]
    /// Labels with a colon that aren't people: a label seen only once is
    /// never taken for a speaker if it is one of these (one seen twice still is).
    static let notSpeakers: Set<String> = [
        "note", "notes", "nb", "n.b.", "ps", "p.s.", "question", "questions", "answer", "q", "a", "summary", "comment",
        "comments", "topic", "time", "date", "location", "place", "re", "subject", "example", "update", "tip", "warning",
        "important", "edit", "source", "transcript", "recording", "interview", "duration", "participants", "attendees",
        "present", "absent", "agenda", "action", "actions", "title", "author", "project", "context", "background",
        "reminder", "todo", "quote", "definition", "observation", "observations", "memo", "setting", "purpose", "aim",
        "aims", "goal", "goals", "outcome", "outcomes", "result", "results", "conclusion", "conclusions", "total",
        "translation", "original", "link", "url", "email", "phone", "address", "age", "gender", "occupation", "role",
        "yes", "no", "ok", "okay", "well", "so", "and", "but", "right", "sure", "thanks", "um", "uh", "hmm", "oh",
        "yeah", "also", "then", "now", "first", "second", "third", "finally", "however", "anyway", "basically",
        "actually", "like", "please", "hello", "hi", "bye", "sorry",
    ]

    /// The label in comparable form: lowercased, spaces collapsed, no colon
    /// or emphasis marks.
    public static func normalise(_ label: String) -> String {
        var s = label.trimmingCharacters(in: .whitespaces)
        s = s.trimmingCharacters(in: CharacterSet(charactersIn: "*_:"))
        return s.lowercased().split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    }

    /// A line read as a possible header: the label, whether it had a colon,
    /// and where any text after the colon starts (offset within the line).
    struct HeaderLine {
        var label: String
        var colon: Bool
        /// Offset (UTF-16, within the line) of text following "Name:", if any.
        var inlineStart: Int?
        /// A time after the name: "Alice Bob  0:12".
        var timed = false
    }

    /// Reads one line (without its newline) as a header, if it can be one.
    static func header(_ line: String) -> HeaderLine? {
        // "Alice Bob  0:12" (Otter, Zoom): the name, a time, and the turn below.
        let ns = line as NSString
        if let m = trailingTime.firstMatch(in: line, range: NSRange(location: 0, length: ns.length)),
           let h = headerAt(ns.substring(to: m.range.location)), h.inlineStart == nil {
            return HeaderLine(label: h.label, colon: h.colon, inlineStart: nil, timed: true)
        }
        return headerAt(line)
    }

    static func headerAt(_ line: String) -> HeaderLine? {
        let ns = line as NSString
        var i = 0
        let n = ns.length
        func skipSpaces() { while i < n, CharacterSet.whitespaces.contains(UnicodeScalar(ns.character(at: i)) ?? " ") { i += 1 } }
        skipSpaces()
        // A leading timestamp: [00:01:23], (1:02), 00:01:23 -
        if i < n, let m = timestamp.firstMatch(in: line, range: NSRange(location: i, length: n - i)), m.range.location == i {
            i = m.range.location + m.range.length
            skipSpaces()
        }
        // Markdown emphasis before the name.
        while i < n, ns.character(at: i) == 42 || ns.character(at: i) == 95 { i += 1 }   // * _
        let nameStart = i
        // The name runs to a colon or the end of the line.
        var colonAt: Int?
        var j = i
        while j < n {
            let c = ns.character(at: j)
            if c == 58 { colonAt = j; break }   // :
            j += 1
        }
        let nameEnd = colonAt ?? n
        var name = ns.substring(with: NSRange(location: nameStart, length: nameEnd - nameStart))
        name = name.trimmingCharacters(in: CharacterSet.whitespaces.union(CharacterSet(charactersIn: "*_")))
        guard isName(name) else { return nil }
        var inline: Int?
        if let colonAt {
            // "at 10:30" is a time, not a header ("Speaker 6: 2 things" is one).
            if colonAt + 1 < n, let next = UnicodeScalar(ns.character(at: colonAt + 1)),
               CharacterSet.decimalDigits.contains(next), name.last.map({ $0.isNumber }) == true { return nil }
            var k = colonAt + 1
            while k < n, ns.character(at: k) == 42 || ns.character(at: k) == 95 { k += 1 }   // "**Name:**"
            while k < n, CharacterSet.whitespaces.contains(UnicodeScalar(ns.character(at: k)) ?? " ") { k += 1 }
            if k < n { inline = k }   // "Name: text"
        }
        return HeaderLine(label: name, colon: colonAt != nil, inlineStart: inline)
    }

    static let timestamp: NSRegularExpression = {
        // swiftlint:disable:next force_try
        try! NSRegularExpression(pattern: #"[\[\(]?\d{1,2}:\d{2}(:\d{2})?(\.\d+)?[\]\)]?\s*[-–]?"#)
    }()

    /// A time after the name, at the end of the line: "Alice Bob  0:12".
    static let trailingTime: NSRegularExpression = {
        // swiftlint:disable:next force_try
        try! NSRegularExpression(pattern: #"\s+[\[\(]?\d{1,2}:\d{2}(:\d{2})?(\.\d+)?[\]\)]?\s*$"#)
    }()

    static func isName(_ name: String) -> Bool {
        guard !name.isEmpty, name.count <= maxLength, let first = name.first, first.isLetter else { return false }
        let words = name.split(whereSeparator: { $0.isWhitespace })
        guard (1...maxWords).contains(words.count) else { return false }
        if let last = name.last, ".?!,;…\"”'’)".contains(last) {
            // Except a closing bracket ("Participant 5 (nurse)") or a suffix
            // or initial after a name ("Tom Jones Jr.", "John F."): "Dr." or
            // "J." alone is not a name, nor is a sentence.
            let bracket = last == ")" && name.contains("(")
            var stop = false
            if last == ".", words.count >= 2, let w = words.last {
                stop = suffixes.contains(w.lowercased()) || (w.count == 2 && w.first?.isUppercase == true)
            }
            guard bracket || stop else { return false }
        }
        for w in words {
            guard w.allSatisfy({ $0.isLetter || $0.isNumber || "'’-.()#/".contains($0) }) else { return false }
        }
        return true
    }

    /// A label's words are capitalised (or numbers, or name particles after
    /// the first) and it isn't one of `notSpeakers`: for a label seen once.
    public static func looksLikeAPerson(_ label: String) -> Bool {
        let words = label.split(whereSeparator: { $0.isWhitespace })
        guard !words.isEmpty, !notSpeakers.contains(normalise(label)) else { return false }
        for (i, w) in words.enumerated() {
            guard let c = w.drop(while: { $0 == "(" }).first else { return false }
            if c.isUppercase || c.isWholeNumber || (i > 0 && particles.contains(w.lowercased())) { continue }
            return false
        }
        return true
    }

    /// Lines with their UTF-16 ranges, without the newline.
    static func lines(_ text: String) -> [(String, NSRange)] {
        let ns = text as NSString
        var result: [(String, NSRange)] = []
        var start = 0
        let n = ns.length
        while start <= n {
            var end = start
            while end < n, ns.character(at: end) != 10 { end += 1 }
            let r = NSRange(location: start, length: end - start)
            result.append((ns.substring(with: r), r))
            if end >= n { break }
            start = end + 1
        }
        return result
    }

    /// Labels that look like speaker headers. A label counts if it appears
    /// as a header at least twice, or at least once alone on its line with a
    /// colon ("John Smith:"). A label seen once in a header written the way
    /// at least two of those are written ("Name: text", or "Name  0:12")
    /// counts too, if it looks like a person's (`looksLikeAPerson`):
    /// someone who speaks only once.
    public static func candidates(in text: String) -> [SpeakerCandidate] {
        var order: [String] = []
        var found: [String: SpeakerCandidate] = [:]
        var standaloneColon: Set<String> = []
        var forms: [String: Set<String>] = [:]
        for (line, _) in lines(text) {
            guard let h = header(line) else { continue }
            // Plain sentences without a colon ("Okay") must stand alone.
            if !h.colon && h.inlineStart != nil { continue }
            let key = normalise(h.label)
            guard !key.isEmpty else { continue }
            if found[key] == nil {
                order.append(key)
                found[key] = SpeakerCandidate(label: h.label, speaker: key, count: 0, withColon: false)
            }
            found[key]!.count += 1
            if h.colon { found[key]!.withColon = true }
            if h.colon && h.inlineStart == nil { standaloneColon.insert(key) }
            if h.timed {
                forms[key, default: []].insert("timed")
            } else if h.inlineStart != nil {
                forms[key, default: []].insert("inline")
            }
        }
        let confirmed = Set(order.filter { (found[$0]?.count ?? 0) >= 2 || standaloneColon.contains($0) })
        let established = Set(["inline", "timed"].filter { form in
            confirmed.filter { forms[$0]?.contains(form) == true }.count >= 2
        })
        let once = Set(order.filter { k in
            !confirmed.contains(k) && !(forms[k] ?? []).isDisjoint(with: established)
                && looksLikeAPerson(found[k]?.label ?? "")
        })
        return order.compactMap { k in confirmed.contains(k) || once.contains(k) ? found[k] : nil }
    }

    /// The turns in `text`, for the given speakers (normalised labels). A
    /// turn runs from its header to the next header; text before the first
    /// header belongs to no one.
    public static func turns(in text: String, speakers: Set<String>) -> [Turn] {
        guard !speakers.isEmpty else { return [] }
        let ns = text as NSString
        var heads: [(label: String, speaker: String, header: NSRange, bodyStart: Int)] = []
        for (line, range) in lines(text) {
            guard let h = header(line) else { continue }
            let key = normalise(h.label)
            guard speakers.contains(key) else { continue }
            if let inline = h.inlineStart {
                heads.append((h.label, key, NSRange(location: range.location, length: inline), range.location + inline))
            } else {
                heads.append((h.label, key, range, min(ns.length, range.location + range.length + 1)))
            }
        }
        var turns: [Turn] = []
        for (i, h) in heads.enumerated() {
            let end = i + 1 < heads.count ? heads[i + 1].header.location : ns.length
            var a = h.bodyStart, b = end
            while a < b, let u = UnicodeScalar(ns.character(at: a)), CharacterSet.whitespacesAndNewlines.contains(u) { a += 1 }
            while b > a, let u = UnicodeScalar(ns.character(at: b - 1)), CharacterSet.whitespacesAndNewlines.contains(u) { b -= 1 }
            turns.append(Turn(label: h.label, speaker: h.speaker,
                              header: TextSpan(start: h.header.location, length: h.header.length),
                              body: TextSpan(start: a, length: b - a)))
        }
        return turns
    }

    /// The person a label most likely stands for: a researcher or
    /// interviewee whose full name (either order) or unique first name
    /// matches it.
    public static func suggest(_ label: String, researchers: [Researcher], interviewees: [Interviewee]) -> String? {
        let n = normalise(label)
        var people: [(key: String, first: String, last: String)] = researchers.map { ($0.key, $0.firstName, $0.lastName) }
        people += interviewees.map { ($0.key, $0.firstName, $0.lastName) }
        for p in people {
            let full = normalise("\(p.first) \(p.last)"), reversed = normalise("\(p.last) \(p.first)")
            if n == full || n == reversed || n == normalise("\(p.last), \(p.first)") { return p.key }
        }
        let byFirst = people.filter { !$0.first.isEmpty && normalise($0.first) == n }
        if byFirst.count == 1 { return byFirst[0].key }
        return nil
    }

    /// The turn containing `offset`, if any.
    public static func turn(at offset: Int, in turns: [Turn]) -> Turn? {
        // Turns are in order; binary search on header start.
        var lo = 0, hi = turns.count - 1, found: Int?
        while lo <= hi {
            let mid = (lo + hi) / 2
            if turns[mid].header.start <= offset { found = mid; lo = mid + 1 } else { hi = mid - 1 }
        }
        return found.map { turns[$0] }
    }
}

extension SpeakerMap {
    /// Normalised labels that are speakers: assigned to a person, or found
    /// as candidates and not marked as no speaker.
    public func speakers(candidates: [SpeakerCandidate]) -> Set<String> {
        var result = Set(assignments.map { TurnDetector.normalise($0.label) })
        let ignore = Set(ignored.map(TurnDetector.normalise))
        for c in candidates where !ignore.contains(c.speaker) { result.insert(c.speaker) }
        return result
    }
}
