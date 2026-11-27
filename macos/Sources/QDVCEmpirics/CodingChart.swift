import AppKit
import EmpiricsCore
import SwiftUI

/// Reports › Inductive Coding Chart: the active layer's empirical files on the
/// left, linked (M:N) to the open codes with evidence in them, linked to
/// the theorising codes they are evidence for; theorising codes built on other theorising
/// codes sit further right.
///
/// Reports › Interactions Chart: researchers on the left, empirical files in
/// the middle, interviewees on the right, linked where a person is assigned
/// to one of a file's speakers: who has crossed paths with whom, and where.
///
/// Every item is as many lines tall as the toolbar's Lines menu says (icon,
/// title, working identifier). Drag the handle to the right of a column
/// (the grip by its heading) to make it wider or narrower; double-click it
/// for the usual width. Widths are remembered on this Mac, per chart. Click an item to see it in the inspector and
/// light up what it is linked to; double-click to open it. Either chart can
/// open in a window of its own (Open in New Window); while it is there, its
/// page in the main window says so, and closing the window brings it back.
///
/// Like every page, it starts with its scrolling content at the top, with
/// the bar below (docs/MAINTENANCE.md §Layout).
struct ChartPageHost: View {
    @Environment(AppModel.self) private var model
    let kind: ChartKind

    var body: some View {
        if model.poppedOut.contains(kind) {
            ContentUnavailableView {
                Label("The \(kind.title) Is in Its Own Window", systemImage: "macwindow")
            } description: {
                Text("Close that window to bring the chart back here.")
            } actions: {
                Button("Show Window") { model.showChartWindow(kind) }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
            ChartPage(kind: kind, inOwnWindow: false).id(kind)
        }
    }
}

/// A chart's own window (EmpiricsApp): the chart, without the main window
/// around it. Closing it puts the chart back in the main window.
struct ChartWindowContent: View {
    @Environment(AppModel.self) private var model
    let kind: ChartKind

    var body: some View {
        Group {
            if model.isOpen {
                ChartPage(kind: kind, inOwnWindow: true)
            } else {
                ContentUnavailableView("No Project Open", systemImage: kind.symbol,
                                       description: Text("Open a project, then open the chart from its page."))
            }
        }
        .navigationTitle(kind.title)
        .navigationSubtitle(model.isOpen ? model.project.settings.title : "")
        .background(WindowReader(model: model, role: .chart(kind)))
    }
}

struct ChartPage: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openWindow) private var openWindow
    let kind: ChartKind
    /// In its own window: its selection is its own (the main window's
    /// inspector doesn't follow it), and opening an item brings the main
    /// window forward.
    let inOwnWindow: Bool
    @State private var includeUnlinked = false
    @State private var ownSelection: String?
    @State private var flash: ChartFlash?
    /// Each column's width (drag its handle), remembered on this Mac.
    @State private var widths: [CGFloat] = []

    /// A column's usual width, and how narrow or wide it can be made.
    static let nodeWidth: CGFloat = 220
    static let minWidth: CGFloat = 120
    static let maxWidth: CGFloat = 720
    /// One line: the item's frame around the callout font's line.
    static let nodeHeight: CGFloat = 26
    /// Each further line (the callout font's line height, rounded up).
    static let lineStep: CGFloat = ceil(NSLayoutManager().defaultLineHeight(for: .systemFont(ofSize: NSFont.systemFontSize - 1)))
    static let rowGap: CGFloat = 8
    static let columnGap: CGFloat = 96
    static let headerHeight: CGFloat = 34
    static let margin: CGFloat = 20

    static func nodeHeight(lines: Int) -> CGFloat {
        nodeHeight + CGFloat(max(0, lines - 1)) * lineStep
    }

    func makeChart() -> CodingChart {
        switch kind {
        case .coding:
            return CodingChart.make(model.project, layer: model.inductiveLayer?.key ?? "", includeUnlinked: includeUnlinked)
        case .interactions:
            // Speakers as the files show them, matched by name or saved.
            return InteractionsChart.make(model.project, speakers: model.speakersByFile(),
                                          includeUnlinked: includeUnlinked)
        }
    }

    var selection: Binding<String?> {
        if inOwnWindow { return $ownSelection }
        let model = model
        return Binding(get: { model.tableSelection }, set: { model.tableSelection = $0 })
    }

    var body: some View {
        let chart = makeChart()
        VStack(spacing: 0) {
            if chart.columns.allSatisfy(\.isEmpty) {
                empty(chart)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ChartCanvas(model: model, kind: kind, chart: chart, selection: selection, flash: flash,
                            lines: model.rowLines, inOwnWindow: inOwnWindow, widths: widths,
                            onResize: { column, width in setWidth(column, width) },
                            onResizeEnded: { saveWidths() })
            }
            footer(chart)
        }
        .onAppear {
            loadWidths()
            takeFlash()
        }
        .onChange(of: model.chartFlash?.revision) { _, _ in takeFlash() }
    }

    var widthsKey: String { "chartColumnWidths." + kind.rawValue }

    func loadWidths() {
        let stored = UserDefaults.standard.array(forKey: widthsKey) as? [Double] ?? []
        widths = stored.map { CGFloat(min(Double(Self.maxWidth), max(Double(Self.minWidth), $0))) }
    }

    func saveWidths() {
        UserDefaults.standard.set(widths.map { Double($0) }, forKey: widthsKey)
    }

    /// A column's new width, or (nil) its usual one.
    func setWidth(_ column: Int, _ width: CGFloat?) {
        var w = widths
        while w.count <= column { w.append(Self.nodeWidth) }
        w[column] = width.map { min(Self.maxWidth, max(Self.minWidth, $0)) } ?? Self.nodeWidth
        widths = w
    }

    /// Takes a flash request for this chart: shows what it asks for (with
    /// the unlinked items, if it is one of them) and hands it to the canvas.
    func takeFlash() {
        guard let request = model.chartFlash, request.chart == kind else { return }
        model.consumeFlash(request.revision)
        let shown = Set(makeChart().columns.flatMap { $0 })
        if !includeUnlinked, request.keys.contains(where: { !shown.contains($0) }) { includeUnlinked = true }
        flash = request
    }

    @ViewBuilder
    func empty(_ chart: CodingChart) -> some View {
        switch kind {
        case .coding:
            let layerName = model.inductiveLayer?.name ?? "this layer"
            ContentUnavailableView("Nothing to Chart Yet", systemImage: kind.symbol,
                                   description: Text(chart.unlinked > 0
                                       ? "Nothing in \(layerName) is linked yet. Apply open codes to text, and build theorising codes from them."
                                       : "Apply open codes to text in \(layerName), and build theorising codes from them."))
        case .interactions:
            ContentUnavailableView("No Interactions Yet", systemImage: kind.symbol,
                                   description: Text("Assign each transcript's speakers to researchers and interviewees (in a file's inspector), and who met whom, in which file, shows here."))
        }
    }

    func footer(_ chart: CodingChart) -> some View {
        VStack(spacing: 0) {
            Divider()
            HStack(spacing: 10) {
                if kind == .coding {
                    LayerMenu(model: model)
                        .fixedSize()
                }
                Toggle("Show Unlinked Items", isOn: $includeUnlinked)
                    .toggleStyle(.checkbox)
                    .help(kind == .coding
                          ? "Also show empirical files, open codes and theorising codes that nothing links to yet"
                          : "Also show researchers, empirical files and interviewees that no speaker links to yet")
                Spacer(minLength: 8)
                Text(summary(chart))
                    .font(.caption).foregroundStyle(.secondary).monospacedDigit()
                    .lineLimit(1)
                if !inOwnWindow {
                    Button {
                        openWindow(id: kind.windowID)
                    } label: {
                        Label("Open in New Window", systemImage: "macwindow.badge.plus")
                    }
                    .help("Show the chart in a window of its own (close that window to bring it back here)")
                }
            }
            .controlSize(.small)
            .padding(8)
        }
    }

    func summary(_ chart: CodingChart) -> String {
        func count(_ n: Int, _ noun: String) -> String { "\(n) \(noun)\(n == 1 ? "" : "s")" }
        let first = chart.columns.first?.count ?? 0
        let second = chart.columns.count > 1 ? chart.columns[1].count : 0
        let rest = chart.columns.dropFirst(2).reduce(0) { $0 + $1.count }
        var text: String
        switch kind {
        case .coding:
            text = "\(count(first, "file")) · \(second) open · \(count(rest, "theorising code"))"
        case .interactions:
            text = "\(count(first, "researcher")) · \(count(second, "file")) · \(count(rest, "interviewee"))"
        }
        if chart.unlinked > 0, !includeUnlinked { text += " · \(chart.unlinked) unlinked not shown" }
        return text
    }
}

/// The chart itself: column headings, Bézier links in a Canvas, and the
/// items. (Takes the model directly: its items carry context menus.)
struct ChartCanvas: View {
    let model: AppModel
    let kind: ChartKind
    let chart: CodingChart
    var selection: Binding<String?>
    var flash: ChartFlash?
    var lines: Int
    var inOwnWindow: Bool
    /// Each column's width (fewer than the columns: the rest are usual).
    var widths: [CGFloat] = []
    /// A column dragged to a new width, or (nil) reset to the usual one.
    var onResize: (Int, CGFloat?) -> Void = { _, _ in }
    var onResizeEnded: () -> Void = {}
    @State private var flashing: Set<String> = []
    @State private var flashOn = false
    /// The column being resized, and its width when the drag began.
    @State private var resizing: (column: Int, width: CGFloat)?

    typealias P = ChartPage

    struct Layout {
        var frames: [String: CGRect] = [:]
        var size: CGSize = .zero
        var headers: [(title: String, x: CGFloat, width: CGFloat)] = []
    }

    static func width(_ widths: [CGFloat], _ column: Int) -> CGFloat {
        column < widths.count ? widths[column] : P.nodeWidth
    }

    static func titles(_ kind: ChartKind, columns: Int) -> [String] {
        switch kind {
        case .coding:
            return (0..<columns).map { (c: Int) -> String in
                switch c {
                case 0: return "Empirical Files"
                case 1: return "Open Codes"
                default: return columns > 3 ? "Theorising Codes · Level \(c - 1)" : "Theorising Codes"
                }
            }
        case .interactions:
            return Array(["Researchers", "Empirical Files", "Interviewees"].prefix(columns))
        }
    }

    static func layout(_ chart: CodingChart, kind: ChartKind, lines: Int, widths: [CGFloat] = []) -> Layout {
        var l = Layout()
        let nodeHeight = P.nodeHeight(lines: lines)
        let tallest = chart.columns.map(\.count).max() ?? 0
        let fullHeight = CGFloat(tallest) * (nodeHeight + P.rowGap) - P.rowGap
        let headings = titles(kind, columns: chart.columns.count)
        var x = P.margin
        for (c, column) in chart.columns.enumerated() {
            let w = width(widths, c)
            let height = CGFloat(column.count) * (nodeHeight + P.rowGap) - P.rowGap
            let top = P.margin + P.headerHeight + max(0, (fullHeight - height) / 2)
            for (r, key) in column.enumerated() {
                l.frames[key] = CGRect(x: x, y: top + CGFloat(r) * (nodeHeight + P.rowGap),
                                       width: w, height: nodeHeight)
            }
            l.headers.append((c < headings.count ? headings[c] : "", x, w))
            x += w + P.columnGap
        }
        l.size = CGSize(width: max(P.margin * 2, x - P.columnGap + P.margin),
                        height: P.margin * 2 + P.headerHeight + max(0, fullHeight))
        return l
    }

    var body: some View {
        let layout = Self.layout(chart, kind: kind, lines: lines, widths: widths)
        let selected = selection.wrappedValue.flatMap { layout.frames[$0] != nil ? $0 : nil }
        let lit: Set<String> = selected.map { chart.connected(to: $0) } ?? []
        ScrollViewReader { proxy in
            ScrollView([.horizontal, .vertical]) {
                ZStack(alignment: .topLeading) {
                    // Clicking the background clears the selection.
                    Color(nsColor: .textBackgroundColor)
                        .contentShape(Rectangle())
                        .onTapGesture { selection.wrappedValue = nil }
                    links(layout, lit: lit, selected: selected)
                        .allowsHitTesting(false)
                    // Where each item is, for scrolling to it: placed (not
                    // offset), so the scroll view knows where they are.
                    ForEach(Array(layout.frames.keys).sorted(), id: \.self) { key in
                        if let frame = layout.frames[key] {
                            Color.clear
                                .frame(width: frame.width, height: frame.height)
                                .id(key)
                                .position(x: frame.midX, y: frame.midY)
                                .allowsHitTesting(false)
                        }
                    }
                    ForEach(Array(layout.headers.enumerated()), id: \.offset) { _, h in
                        Text(h.title)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .frame(width: h.width, alignment: .leading)
                            .offset(x: h.x + 4, y: P.margin)
                    }
                    // A handle to the right of each column, to resize it:
                    // placed (not offset), so it can be hovered and dragged.
                    ForEach(Array(layout.headers.enumerated()), id: \.offset) { c, h in
                        ColumnHandle(height: layout.size.height,
                                     onDrag: { dx in
                                         let start = resizing?.column == c ? resizing!.width : h.width
                                         if resizing?.column != c { resizing = (c, h.width) }
                                         onResize(c, start + dx)
                                     },
                                     onEnd: {
                                         resizing = nil
                                         onResizeEnded()
                                     },
                                     onReset: {
                                         onResize(c, nil)
                                         onResizeEnded()
                                     })
                            .position(x: h.x + h.width + ColumnHandle.inset, y: layout.size.height / 2)
                    }
                    ForEach(chart.columns.flatMap { $0 }, id: \.self) { key in
                        if let frame = layout.frames[key] {
                            ChartNode(model: model, key: key, lines: lines, selected: key == selected,
                                      dimmed: selected != nil && !lit.contains(key),
                                      flashing: flashOn && flashing.contains(key),
                                      onSelect: { selection.wrappedValue = key },
                                      onOpen: { open(key) })
                                .frame(width: frame.width, height: frame.height)
                                .offset(x: frame.minX, y: frame.minY)
                        }
                    }
                }
                .frame(width: layout.size.width, height: layout.size.height, alignment: .topLeading)
            }
            .background(Color(nsColor: .textBackgroundColor))
            .task(id: flash?.revision ?? 0) {
                guard let request = flash, let first = request.keys.first(where: { layout.frames[$0] != nil })
                    ?? request.keys.first else { return }
                // Let the page (and any items just let in) settle first.
                try? await Task.sleep(nanoseconds: 120_000_000)
                selection.wrappedValue = first
                withAnimation(.easeInOut(duration: 0.35)) { proxy.scrollTo(first, anchor: .center) }
                flashing = Set(request.keys)
                for step in 0..<6 {
                    withAnimation(.easeInOut(duration: 0.18)) { flashOn = step % 2 == 0 }
                    try? await Task.sleep(nanoseconds: 300_000_000)
                }
                flashOn = false
                flashing = []
            }
        }
    }

    func open(_ key: String) {
        if inOwnWindow { model.openKeyInMainWindow(key) } else { model.openKey(key) }
    }

    func links(_ layout: Layout, lit: Set<String>, selected: String?) -> some View {
        let edges = chart.edges
        let colours: [String: Color] = Dictionary(uniqueKeysWithValues: edges.map(\.to).uniqued().compactMap { k in
            model.project.code(k).map { (k, $0.color) }
        })
        return Canvas { context, _ in
            for e in edges {
                guard let a = layout.frames[e.from], let b = layout.frames[e.to] else { continue }
                let start = CGPoint(x: a.maxX, y: a.midY)
                let end = CGPoint(x: b.minX, y: b.midY)
                let dx = max(40, (end.x - start.x) / 2)
                var path = Path()
                path.move(to: start)
                path.addCurve(to: end, control1: CGPoint(x: start.x + dx, y: start.y),
                              control2: CGPoint(x: end.x - dx, y: end.y))
                let on = selected != nil && lit.contains(e.from) && lit.contains(e.to)
                let colour = colours[e.to] ?? .gray
                if selected == nil {
                    context.stroke(path, with: .color(colour.opacity(0.45)), lineWidth: 1.2)
                } else if on {
                    context.stroke(path, with: .color(colour.opacity(0.95)), lineWidth: 2.2)
                } else {
                    context.stroke(path, with: .color(Color.gray.opacity(0.12)), lineWidth: 1)
                }
            }
        }
        .frame(width: layout.size.width, height: layout.size.height)
    }
}

/// The handle to the right of a chart's column: drag it to resize the
/// column, double-click it for the usual width. A grip by the heading
/// shows where it is; the whole height can be dragged.
struct ColumnHandle: View {
    var height: CGFloat
    /// The horizontal distance dragged, from where the drag began.
    var onDrag: (CGFloat) -> Void
    var onEnd: () -> Void
    var onReset: () -> Void
    @State private var hovering = false

    /// How far right of the column's edge it sits (in the gap).
    static let inset: CGFloat = 8

    var body: some View {
        ZStack(alignment: .top) {
            Rectangle()
                .fill(Color.accentColor.opacity(hovering ? 0.45 : 0))
                .frame(width: 2, height: height)
            Capsule()
                .fill(Color.secondary.opacity(hovering ? 0.8 : 0.35))
                .frame(width: 3, height: 16)
                .padding(.top, ChartPage.margin + 1)
        }
        .frame(width: 12, height: height)
        .contentShape(Rectangle())
        .onHover { inside in
            hovering = inside
            if inside { NSCursor.resizeLeftRight.push() } else { NSCursor.pop() }
        }
        // Measured in the window, which doesn't move as the column (and so
        // this handle) does.
        .gesture(DragGesture(minimumDistance: 1, coordinateSpace: .global)
            .onChanged { onDrag($0.translation.width) }
            .onEnded { _ in onEnd() })
        .onTapGesture(count: 2) { onReset() }
        .help("Drag to make the column wider or narrower; double-click for its usual width")
    }
}

/// One item in the chart (icon, title, working identifier), as many lines
/// tall as asked, its text centred top to bottom however short it is.
struct ChartNode: View {
    let model: AppModel
    var key: String
    var lines: Int
    var selected: Bool
    var dimmed: Bool
    var flashing: Bool
    var onSelect: () -> Void
    var onOpen: () -> Void

    var body: some View {
        ItemLine(model: model, key: key, iconWidth: 16, lines: lines)
            .font(.callout)
            .padding(.horizontal, 7)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 6)
                    .fill(flashing ? Color.accentColor.opacity(0.35)
                          : selected ? Color.accentColor.opacity(0.16) : Color(nsColor: .controlBackgroundColor))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 6)
                    .strokeBorder(flashing || selected ? Color.accentColor : Color.primary.opacity(0.14),
                                  lineWidth: flashing ? 2.5 : selected ? 1.5 : 0.5)
            )
            .opacity(dimmed && !flashing ? 0.35 : 1)
            .contentShape(Rectangle())
            .onTapGesture(count: 2) { onOpen() }
            .simultaneousGesture(TapGesture().onEnded { onSelect() })
            .contextMenu {
                Button("Open") { onOpen() }
                if let item = model.item(forKey: key) {
                    Button("Add to Working Area") { model.addToWorkingArea(item) }
                        .disabled(model.workingArea.contains(item))
                }
            }
    }
}

extension Sequence where Element: Hashable {
    /// The elements in order, without repeats.
    func uniqued() -> [Element] {
        var seen = Set<Element>()
        return filter { seen.insert($0).inserted }
    }
}
