import AppKit
import EmpiricsCore
import SwiftUI

// The two charts (the Inductive Coding Chart and the Interactions Chart):
// flashing items in them from a file's page, popping them out into windows
// of their own, and what ⌘W closes.

/// A chart that can be shown in the main window or in a window of its own.
enum ChartKind: String, CaseIterable, Identifiable, Hashable {
    case coding, interactions

    var id: String { rawValue }

    /// The id of its own window's scene (EmpiricsApp).
    var windowID: String { "chart-" + rawValue }

    var title: String {
        switch self {
        case .coding: return "Inductive Coding Chart"
        case .interactions: return "Interactions Chart"
        }
    }

    var symbol: String {
        switch self {
        case .coding: return "point.3.connected.trianglepath.dotted"
        case .interactions: return "person.2.wave.2"
        }
    }

    /// Its page in the main window.
    var page: SidebarItem {
        switch self {
        case .coding: return .codingChart
        case .interactions: return .interactionsChart
        }
    }
}

/// A request for a chart to scroll to some items and flash them.
struct ChartFlash: Equatable {
    var chart: ChartKind
    var keys: [String]
    var revision: Int
}

/// Which of the app's windows has the keyboard focus.
enum KeyWindowRole: Equatable {
    case main
    case chart(ChartKind)
    /// The welcome window, Settings, a panel, or none.
    case other
}

extension AppModel {
    // MARK: Flashing

    /// The open codes of the coded selection at a point of a file: the
    /// smallest relevant selection there with any, in the active layer (its
    /// highlights) or else in another inductive layer shown beside it (its
    /// underlines). Only inductive layers have open codes.
    func openCodes(file: String, page: Int?, offset: Int) -> [String] {
        let others = project.layers.filter { $0.key != activeLayerKey && isLayerVisible($0.key) }
        var layers: [CodingLayer] = []
        if let active = activeLayer { layers.append(active) }
        layers += others
        for layer in layers where layer.isInductive {
            let hits = (layer.selections[file] ?? []).filter {
                !$0.irrelevant && $0.segment == nil && $0.contains(page: page, offset: offset)
                    && !(index.codesForSelection[$0.key] ?? []).isEmpty
            }
            if let hit = hits.min(by: { $0.totalLength < $1.totalLength }) {
                return openCodes(selection: hit.key)
            }
        }
        return []
    }

    /// A selection's open codes (none for other selections).
    func openCodes(selection key: String) -> [String] {
        (index.codesForSelection[key] ?? []).filter { project.code($0) != nil }.uniqued()
    }

    /// Double-click on a highlight (or an underline): opens the Inductive
    /// Coding Chart and flashes the selection's open codes. False (nothing
    /// done) where there is no coded selection, so the click selects a word
    /// as usual.
    func flashOpenCodes(file: String, page: Int?, offset: Int) -> Bool {
        let codes = openCodes(file: file, page: page, offset: offset)
        guard !codes.isEmpty else { return false }
        // Not during the click: the view under it may go away.
        DispatchQueue.main.async { [weak self] in self?.flashCodes(codes) }
        return true
    }

    /// Double-click on a coding stripe or a code's name in the right margin.
    func flashOpenCodes(selection key: String) {
        let codes = openCodes(selection: key)
        guard !codes.isEmpty else { return }
        DispatchQueue.main.async { [weak self] in self?.flashCodes(codes) }
    }

    /// Flashes open codes in the Inductive Coding Chart, which shows one
    /// inductive layer: theirs, made active if it isn't the chart's already.
    func flashCodes(_ codes: [String]) {
        guard let first = codes.first else { return }
        if let layer = index.layerOf[first], layer != inductiveLayer?.key { setActiveLayer(layer) }
        flash(codes, in: .coding)
    }

    /// Double-click on a speaker's name: opens the Interactions Chart and
    /// flashes the researcher or interviewee.
    func flashPerson(_ key: String) {
        guard project.researcher(key) != nil || project.interviewee(key) != nil else { return }
        flash([key], in: .interactions)
    }

    /// Shows a chart (its window if it is popped out, else its page) and asks
    /// it to scroll to the items and flash them.
    func flash(_ keys: [String], in chart: ChartKind) {
        flashCounter += 1
        chartFlash = ChartFlash(chart: chart, keys: keys, revision: flashCounter)
        if poppedOut.contains(chart), let window = chartWindows[chart] {
            window.makeKeyAndOrderFront(nil)
        } else {
            sidebar = chart.page
        }
    }

    /// The chart has taken the flash request.
    func consumeFlash(_ revision: Int) {
        DispatchQueue.main.async { [weak self] in
            if self?.chartFlash?.revision == revision { self?.chartFlash = nil }
        }
    }

    // MARK: Windows

    /// A window was found for one of the app's views.
    func register(_ window: NSWindow?, as role: KeyWindowRole) {
        switch role {
        case .main:
            mainWindow = window
        case .chart(let kind):
            if let window {
                chartWindows[kind] = window
                poppedOut.insert(kind)
            }
        case .other:
            break
        }
        windowBecameKey(NSApp.keyWindow)
    }

    func windowBecameKey(_ window: NSWindow?) {
        let role: KeyWindowRole
        if let window, window === mainWindow {
            role = .main
        } else if let window, let kind = chartWindows.first(where: { $0.value === window })?.key {
            role = .chart(kind)
        } else {
            role = .other
        }
        if role != keyWindow { keyWindow = role }
    }

    /// A chart's window closed: the chart is back in the main window.
    func chartWindowClosed(_ kind: ChartKind) {
        chartWindows[kind] = nil
        poppedOut.remove(kind)
        if keyWindow == .chart(kind) { keyWindow = .other }
    }

    /// The main window closed: the charts' windows go with it.
    func mainWindowClosed() {
        closeChartWindows()
    }

    func closeChartWindows() {
        for (kind, window) in chartWindows {
            chartWindowClosed(kind)
            window.close()
        }
    }

    /// Brings a popped-out chart's window to the front.
    func showChartWindow(_ kind: ChartKind) {
        chartWindows[kind]?.makeKeyAndOrderFront(nil)
    }

    /// Opens an item from a chart's own window, in the main window.
    func openKeyInMainWindow(_ key: String) {
        openKey(key)
        mainWindow?.makeKeyAndOrderFront(nil)
    }

    // MARK: ⌘W

    /// File › Close's title, for what ⌘W does where the focus is.
    var closeCommandTitle: String {
        switch keyWindow {
        case .chart: return "Close Window"
        case .main where workingAreaTab != nil: return "Remove from Working Area"
        default: return "Close"
        }
    }

    var canClose: Bool {
        switch keyWindow {
        case .chart: return true
        case .main: return workingAreaTab != nil
        case .other: return false
        }
    }

    /// ⌘W: closes a chart's own window (as its close button does), or takes
    /// the item on show out of the Working Area; elsewhere, nothing.
    func closeCommand() {
        switch keyWindow {
        case .chart(let kind):
            chartWindows[kind]?.performClose(nil)
        case .main:
            closeWorkingAreaTab()
        case .other:
            break
        }
    }

    // MARK: Protocols

    /// Opens a protocol's page in its editor (Edit Items…, a new protocol).
    func editProtocolItems(_ key: String) {
        guard project.protocols[key] != nil else { return }
        protocolToEdit = key
        show(.studyProtocol(key))
    }
}

/// Finds the window a SwiftUI view is in and reports it to the model, with
/// when it becomes key and when it closes. Put it in a view's background.
struct WindowReader: NSViewRepresentable {
    let model: AppModel
    let role: KeyWindowRole

    func makeNSView(context: Context) -> WindowReaderView {
        let view = WindowReaderView()
        let model = model
        let role = role
        view.onWindow = { [weak model] window in model?.register(window, as: role) }
        view.onAnyKey = { [weak model] window in model?.windowBecameKey(window) }
        view.onClose = { [weak model] in
            switch role {
            case .main: model?.mainWindowClosed()
            case .chart(let kind): model?.chartWindowClosed(kind)
            case .other: break
            }
        }
        return view
    }

    func updateNSView(_ nsView: WindowReaderView, context: Context) {}

    static func dismantleNSView(_ nsView: WindowReaderView, coordinator: ()) {
        NotificationCenter.default.removeObserver(nsView)
    }
}

final class WindowReaderView: NSView {
    var onWindow: ((NSWindow?) -> Void)?
    /// Any of the app's windows became key.
    var onAnyKey: ((NSWindow?) -> Void)?
    var onClose: (() -> Void)?
    private weak var observed: NSWindow?

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        guard window !== observed else { return }
        let center = NotificationCenter.default
        center.removeObserver(self)
        observed = window
        center.addObserver(self, selector: #selector(anyBecameKey(_:)), name: NSWindow.didBecomeKeyNotification, object: nil)
        if let window {
            center.addObserver(self, selector: #selector(windowWillClose(_:)), name: NSWindow.willCloseNotification,
                               object: window)
        }
        onWindow?(window)
    }

    @objc private func anyBecameKey(_ note: Notification) {
        onAnyKey?(note.object as? NSWindow)
    }

    @objc private func windowWillClose(_ note: Notification) {
        onClose?()
    }

    override func hitTest(_ point: NSPoint) -> NSView? { nil }
}
