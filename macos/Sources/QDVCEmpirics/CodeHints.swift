import AppKit
import EmpiricsCore
import SwiftUI

// The hints in a file's top-right and bottom-right corners: up to three open
// codes of the selections above what is on screen, and up to three below,
// that aren't also on screen (nearest first), "and N more" for the rest.
// Click one to go to its nearest selection. Only on inductive layers (the
// only ones with open codes).

/// What the hints show (OffscreenCodes in the core). Kept apart from the
/// file's page, so only the hints redraw as the file scrolls.
@Observable
final class CodeHintsState {
    private(set) var above: [OffscreenCodes.Hint] = []
    private(set) var below: [OffscreenCodes.Hint] = []
    @ObservationIgnored private var marks: [OffscreenCodes.Mark] = []
    @ObservationIgnored private var visible: ClosedRange<Double> = 0...0

    /// New places for the selections, or a new part of the file on screen.
    /// On the main actor, as the model is (the class itself isn't, so a
    /// view's `@State` can create it).
    @MainActor
    func update(_ model: AppModel, marks: [OffscreenCodes.Mark]? = nil, visible: ClosedRange<Double>? = nil) {
        if let marks { self.marks = marks }
        if let visible { self.visible = visible }
        var result: (above: [OffscreenCodes.Hint], below: [OffscreenCodes.Hint]) = ([], [])
        if model.activeLayer?.isInductive == true, self.visible.upperBound > self.visible.lowerBound {
            result = OffscreenCodes.compute(self.marks, visibleTop: self.visible.lowerBound,
                                            visibleBottom: self.visible.upperBound) { model.openCodes(selection: $0) }
        }
        if result.above != above { above = result.above }
        if result.below != below { below = result.below }
    }
}

/// The two hints, in the corners of the part of the file on screen. (Takes
/// the model directly: it is also laid over the PDF view.)
struct OffscreenCodeHints: View {
    let model: AppModel
    let state: CodeHintsState

    var body: some View {
        VStack(alignment: .trailing, spacing: 0) {
            if !state.above.isEmpty {
                CodeHintPanel(model: model, hints: state.above, above: true)
            }
            Spacer(minLength: 8)
            if !state.below.isEmpty {
                CodeHintPanel(model: model, hints: state.below, above: false)
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .trailing)
    }
}

/// Up to three open codes above (or below) the screen, and "and N more".
struct CodeHintPanel: View {
    let model: AppModel
    var hints: [OffscreenCodes.Hint]
    var above: Bool

    static let shown = 3

    var body: some View {
        VStack(alignment: .trailing, spacing: 3) {
            Label(above ? "Above" : "Below", systemImage: above ? "arrow.up" : "arrow.down")
                .font(.caption2)
                .foregroundStyle(.secondary)
            ForEach(hints.prefix(Self.shown)) { hint in
                Button {
                    model.showSelection(hint.selection)
                } label: {
                    label(hint.code)
                }
                .buttonStyle(.plain)
                .help("Go to the nearest selection \(above ? "above" : "below") with \(model.itemTitle(hint.code))")
            }
            if hints.count > Self.shown {
                Menu("and \(hints.count - Self.shown) more") {
                    ForEach(hints.dropFirst(Self.shown)) { hint in
                        Button(model.itemTitle(hint.code)) { model.showSelection(hint.selection) }
                    }
                }
                .menuStyle(.button)
                .buttonStyle(.borderless)
                .menuIndicator(.hidden)
                .font(.caption)
                .fixedSize()
                .help("The other open codes \(above ? "above" : "below") the screen")
            }
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 6)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Color.primary.opacity(0.1)))
        .shadow(color: .black.opacity(0.12), radius: 6, y: 2)
    }

    func label(_ code: String) -> some View {
        let color = model.project.code(code)?.color ?? .gray
        return HStack(spacing: 5) {
            CodeDot(color: color, size: 8)
            Text(model.itemTitle(code))
                .lineLimit(1)
                .truncationMode(.tail)
                .frame(maxWidth: 200, alignment: .trailing)
                .fixedSize(horizontal: true, vertical: false)
            WorkingBadge(text: model.wid(code), color: color)
        }
        .font(.caption)
        .contentShape(Rectangle())
    }
}

/// The part of a FillingScroll's content on screen, in the content's own
/// coordinates, reported as it scrolls (as SpeakerMargin finds it). Put it
/// in the background of the scrolled content.
struct VisibleRangeReader: View {
    var onChange: @MainActor (ClosedRange<Double>) -> Void

    var body: some View {
        GeometryReader { geo in
            let space = NamedCoordinateSpace.named(ScrollSpace.document)
            let viewport = geo.bounds(of: space)
            let top = Double(viewport?.minY ?? max(0, -geo.frame(in: space).minY))
            let bottom = Double(viewport?.maxY ?? CGFloat(top) + 800)
            Color.clear
                .onAppear { onChange(top...max(top, bottom)) }
                .onChange(of: [top, bottom]) { _, v in onChange(v[0]...max(v[0], v[1])) }
        }
        .allowsHitTesting(false)
    }
}
