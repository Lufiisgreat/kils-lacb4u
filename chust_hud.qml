import QtQuick
import QtQuick.Window
import QtQuick.Shapes
import org.kde.layershell as LayerShell

Window {
    id: hud
    property bool guideMode: false
    property var guide: []
    property var guideBounds: []
    property var boardFrame: []
    property var evaluation: []
    property var threats: []
    property var opponentReply: []
    readonly property color replyAccent: "#8ed1ff"
    property var engineLine: []
    property bool showEvaluation: true
    property bool whiteAtBottom: true
    property string guideComment: ""
    property string guidePromotion: ""
    property string autoComment: ""
    readonly property bool suggesting: guide.length === 7
    readonly property color moveAccent: tacticColor(guideComment)
    readonly property color primaryInk: "#202127"
    readonly property color primaryOutline: "#f1ede3"
    readonly property bool fullOverlay: guideMode || (showEvaluation && boardKnown)

    function crossesArrow(x: real, y: real, width: real, height: real,
                          from: point, to: point, cell: real, trim: real): bool {
        const dx = to.x - from.x, dy = to.y - from.y
        const length = Math.hypot(dx, dy)
        if (length <= 0) return false
        // Clip the visible arrow segment to the padded label rectangle.
        let start = cell * 0.24 / length
        let end = 1 - trim / length
        const axes = [[from.x, dx, x - 8, x + width + 8],
                      [from.y, dy, y - 8, y + height + 8]]
        for (const [origin, delta, low, high] of axes) {
            if (delta === 0) {
                if (origin < low || origin > high) return false
                continue
            }
            const first = (low - origin) / delta
            const second = (high - origin) / delta
            start = Math.max(start, Math.min(first, second))
            end = Math.min(end, Math.max(first, second))
            if (start > end) return false
        }
        return true
    }

    function placeTag(target: point, cell: real, width: real, height: real,
                      below: bool, obstacles: var): point {
        const margin = 6, gap = cell / 2 + 7
        const centered = target.x - width / 2
        const above = Qt.point(centered, target.y - gap - height)
        const under = Qt.point(centered, target.y + gap)
        const left = Qt.point(target.x - gap - width, target.y - height / 2)
        const right = Qt.point(target.x + gap, target.y - height / 2)
        const candidates = below ? [under, above, right, left] : [above, under, right, left]
        let best = candidates[0], bestCost = Infinity
        for (const candidate of candidates) {
            const x = Math.max(margin, Math.min(hud.width - width - margin, candidate.x))
            const y = Math.max(margin, Math.min(hud.height - height - margin, candidate.y))
            let cost = Math.abs(candidate.x - x) + Math.abs(candidate.y - y)
            if (suggesting && crossesArrow(x, y, width, height, Qt.point(arrow.x, arrow.y),
                                           Qt.point(arrow.x + arrow.dx, arrow.y + arrow.dy), arrow.cell, 0))
                cost += 400
            if (hasReply && crossesArrow(x, y, width, height, replyArrow.from, replyArrow.to,
                                         replyArrow.cell, 0)) cost += 1000
            if (suggesting && boardKnown && threats.some(function(threat) {
                return crossesArrow(x, y, width, height, squareCenter(threat[1]),
                                    squareCenter(threat[2]), cell, cell * 0.19)
            })) cost += 1000
            for (const item of obstacles) {
                if (!item || !item.visible) continue
                const dx = Math.min(x + width + 5, item.x + item.width) - Math.max(x - 5, item.x)
                const dy = Math.min(y + height + 5, item.y + item.height) - Math.max(y - 5, item.y)
                if (dx > 0 && dy > 0) cost += 500 + dx * dy
            }
            if (cost < bestCost) {
                bestCost = cost
                best = Qt.point(x, y)
            }
        }
        return best
    }

    function replyDescription(notation: string, square: string): string {
        if (/^[O0]-[O0]/.test(notation)) {
            return notation.split("-").length > 2 ? "Castle queenside" : "Castle kingside"
        }
        const pieces = {K: "King", Q: "Queen", R: "Rook", B: "Bishop", N: "Knight"}
        const piece = pieces[notation[0]] || "Pawn"
        const promotion = notation.match(/=([QRBN])/)
        return piece + " to " + square + (promotion ? " · promotes to " + pieces[promotion[1]].toLowerCase() : "")
    }

    function tacticColor(comment: string): color {
        const text = comment.toLowerCase().trim()
        if (text.startsWith("checkmate")) return "#ffd278"
        if (text === "brilliant move") return "#58e1d1"
        if (/^(save |defend |stop |prevent |block check|escape check|capture the checker|only legal move|only move that holds)/.test(text))
            return "#8fc9ff"
        if (/^(promote |passed pawn|advance a passed pawn)/.test(text))
            return "#f0a9cf"
        if (/^(threatens |skewer|pin |double attack|attack queen|fork |knight fork|pawn fork)/.test(text))
            return "#c8b5ff"
        if (/\bcheck\b/.test(text)) return "#ff9e99"
        if (/^(capture |recapture |trade |en passant)/.test(text)) return "#f3b17c"
        if (/^(castle |develop |rook to )/.test(text)) return "#b7d6a4"
        return "#f2f0e6"
    }

    width: fullOverlay ? Screen.width : 384
    height: fullOverlay ? Screen.height : content.implicitHeight + 56
    color: "transparent"
    flags: Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus
    visible: false

    LayerShell.Window.scope: "chust-hud"
    LayerShell.Window.layer: LayerShell.Window.LayerOverlay
    LayerShell.Window.anchors: LayerShell.Window.AnchorTop | LayerShell.Window.AnchorRight
    LayerShell.Window.exclusionZone: -1
    LayerShell.Window.keyboardInteractivity: LayerShell.Window.KeyboardInteractivityNone
    LayerShell.Window.activateOnShow: false

    property string headline: "Looking for a match"
    property string detail: "Automatic color detection"
    property string currentSide: ""
    property string currentRating: ""
    property string currentIcon: ""
    property var recentMoves: []
    property bool compact: false

    component MoveSide: Rectangle {
        id: pill
        required property string side
        readonly property bool isChust: side !== "Opponent"
        width: 76
        height: 20
        radius: 5
        color: isChust ? "#304534" : "transparent"
        border.color: isChust ? "#526946" : "#777777"
        Text {
            anchors.centerIn: parent
            text: pill.side
            color: pill.isChust ? "#e4f5d5" : "#e4e4e4"
            font.pixelSize: 11
            font.family: "Inter"
            font.bold: true
        }
    }

    component Rating: Row {
        id: badge
        required property string rating
        required property string icon
        spacing: 6

        readonly property color ink: rating === "Reviewing" || rating === "Unrated" ? "#b1aca5" : "#f3f1ed"

        Image {
            width: 20
            height: 20
            visible: badge.icon.length > 0
            source: badge.icon
            sourceSize: Qt.size(48, 48)
            fillMode: Image.PreserveAspectFit
            mipmap: true
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: badge.rating
            color: badge.ink
            font.pixelSize: 12
            font.bold: true
        }
    }

    readonly property real boardScaleX: hud.width / (boardFrame[0] || guide[5] || 1)
    readonly property real boardScaleY: hud.height / (boardFrame[1] || guide[6] || 1)
    readonly property real boardX: (guideBounds[0] || 0) * boardScaleX
    readonly property real boardY: (guideBounds[1] || 0) * boardScaleY
    readonly property real boardWidth: (guideBounds[2] || 0) * boardScaleX
    readonly property real boardHeight: (guideBounds[3] || 0) * boardScaleY
    readonly property bool boardKnown: guideBounds[2] > 0 && guideBounds[3] > 0
    readonly property bool hasReply: suggesting && boardKnown && opponentReply.length > 0

    function squareCenter(square: string): point {
        const file = square.charCodeAt(0) - 97
        const rank = Number(square[1]) - 1
        const col = whiteAtBottom ? file : 7 - file
        const row = whiteAtBottom ? 7 - rank : rank
        return Qt.point(boardX + (col + 0.5) * boardWidth / 8,
                        boardY + (row + 0.5) * boardHeight / 8)
    }

    Item {
        id: evaluationRail
        readonly property bool roomOnLeft: hud.boardX >= 58
        readonly property bool mate: hud.evaluation[0] === "mate"
        readonly property real score: Number(hud.evaluation[1] || 0)
        readonly property real whiteShare: mate ? (score > 0 ? 1 : 0)
            : 0.5 + Math.max(-0.48, Math.min(0.48, Math.atan(score / 320) / Math.PI))
        readonly property real bottomShare: hud.whiteAtBottom ? whiteShare : 1 - whiteShare
        readonly property string advantage: hud.evaluation.length !== 2 ? "—" : score === 0 ? "0.0"
            : (score > 0 ? "W " : "B ") + (mate ? "M" + Math.abs(score) : "+" + (Math.abs(score) / 100).toFixed(1))
        readonly property bool roomOnRight: hud.width - hud.boardX - hud.boardWidth >= 58
        visible: hud.showEvaluation && hud.boardKnown
        x: roomOnLeft ? hud.boardX - width - 8
            : roomOnRight ? hud.boardX + hud.boardWidth + 8
            : Math.max(4, hud.boardX + 4)
        y: hud.boardY
        width: 46
        height: hud.boardHeight

        Rectangle {
            id: track
            anchors.horizontalCenter: parent.horizontalCenter
            width: 10
            height: parent.height
            radius: 6
            border.color: "#777983"
            color: hud.whiteAtBottom ? "#25262c" : "#dedfe5"
            clip: true
            Rectangle {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.margins: 1
                height: Math.max(0, (parent.height - 2) * evaluationRail.bottomShare)
                radius: 4
                color: hud.whiteAtBottom ? "#dedfe5" : "#25262c"
            }
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                y: parent.height / 2
                width: parent.width - 2
                height: 1
                color: "#889197"
            }
        }
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            y: Math.max(0, Math.min(parent.height - height,
                track.height * (1 - evaluationRail.bottomShare) - height / 2))
            width: parent.width
            height: 24
            radius: 6
            color: "#ee1b1c22"
            border.color: evaluationRail.mate ? "#ad894d" : "#5c606b"
            Text {
                anchors.centerIn: parent
                text: evaluationRail.advantage
                color: evaluationRail.mate ? "#ffd278" : "#f2f2f4"
                font.family: "JetBrains Mono"
                font.pixelSize: 11
                font.weight: Font.DemiBold
            }
        }
    }

    Repeater {
        model: hud.suggesting && hud.boardKnown ? hud.threats : []
        delegate: Item {
            required property var modelData
            readonly property point from: hud.squareCenter(modelData[1])
            readonly property point to: hud.squareCenter(modelData[2])
            readonly property color ink: modelData[0] === "check" ? "#ff9e99" : "#c8b5ff"
            readonly property real dx: to.x - from.x
            readonly property real dy: to.y - from.y
            readonly property real unit: Math.min(hud.boardWidth, hud.boardHeight) / 8
            x: from.x
            y: from.y
            width: Math.sqrt(dx * dx + dy * dy)
            transformOrigin: Item.TopLeft
            rotation: Math.atan2(dy, dx) * 180 / Math.PI

            opacity: 0.75

            Shape {
                id: threatShape
                width: parent.width
                height: parent.unit
                preferredRendererType: Shape.CurveRenderer
                readonly property real end: parent.width - parent.unit * 0.19
                readonly property real start: parent.unit * 0.24
                readonly property real tip: Math.max(5, Math.min(9, parent.unit * 0.12))
                ShapePath {
                    strokeColor: threatShape.parent.ink
                    strokeWidth: 2
                    strokeStyle: ShapePath.DashLine
                    dashPattern: [3, 2.3]
                    capStyle: ShapePath.RoundCap
                    fillColor: "transparent"
                    startX: threatShape.start
                    startY: 0
                    PathLine { x: threatShape.end; y: 0 }
                }
                ShapePath {
                    strokeColor: threatShape.parent.ink
                    strokeWidth: 2
                    capStyle: ShapePath.RoundCap
                    joinStyle: ShapePath.RoundJoin
                    fillColor: "transparent"
                    startX: threatShape.end - threatShape.tip
                    startY: -threatShape.tip * 0.65
                    PathLine { x: threatShape.end; y: 0 }
                    PathLine { x: threatShape.end - threatShape.tip; y: threatShape.tip * 0.65 }
                }
            }
        }
    }

    component GuideTag: Rectangle {
        id: tag
        required property string label
        required property color ink
        required property point target
        required property real cell
        property string caption: ""
        property bool preferBelow: false
        property var obstacles: []
        readonly property point placement: hud.placeTag(target, cell, width, height, preferBelow, obstacles)
        x: placement.x
        y: placement.y
        width: Math.min(280, Math.max(title.implicitWidth, captionText.implicitWidth) + 22)
        height: tagContent.implicitHeight + 12
        radius: 7
        color: "#f51b1c22"
        border.color: Qt.alpha(ink, 0.38)
        z: 3

        Column {
            id: tagContent
            x: 11
            width: parent.width - 22
            anchors.verticalCenter: parent.verticalCenter
            spacing: 3
            Text {
                id: captionText
                visible: tag.caption.length > 0
                text: tag.caption
                textFormat: Text.PlainText
                color: tag.ink
                font.family: "Inter"
                font.pixelSize: 10
            }
            Text {
                id: title
                width: parent.width
                wrapMode: Text.Wrap
                text: tag.label
                textFormat: Text.PlainText
                color: tag.caption ? "#f0f2f5" : tag.ink
                font.family: "Inter"
                font.weight: Font.DemiBold
                font.pixelSize: 12
            }
        }
    }

    Repeater {
        id: threatTags
        property int layoutRevision: 0
        onItemAdded: layoutRevision++
        onItemRemoved: layoutRevision++
        model: hud.suggesting && hud.boardKnown ? hud.threats : []
        delegate: GuideTag {
            required property var modelData
            required property int index
            readonly property point source: hud.squareCenter(modelData[1])
            target: hud.squareCenter(modelData[2])
            cell: hud.boardHeight / 8
            preferBelow: source.y >= target.y ? false : true
            ink: modelData[0] === "check" ? "#ffaaa5" : "#d4c1ff"
            label: modelData[0] === "check" ? "Checks king"
                : modelData[3] ? "Attacks " + modelData[3] : "Threat"
            obstacles: index > 0 ? [moveCard, historyCard, threatTags.itemAt(0)] : [moveCard, historyCard]
            visible: !hud.threats.slice(0, index).some(function(other) {
                return other[2] === modelData[2]
            })
        }
    }

    GuideTag {
        id: replyTag
        visible: hud.hasReply
        target: visible ? hud.squareCenter(hud.opponentReply[2]) : Qt.point(0, 0)
        cell: hud.boardHeight / 8
        ink: hud.replyAccent
        preferBelow: target.y >= hud.boardY + cell
        caption: "Opponent · Only reply"
        label: visible ? hud.replyDescription(hud.opponentReply[3], hud.opponentReply[2]) : ""
        obstacles: {
            // itemAt() alone does not notify bindings when delegates appear.
            const revision = threatTags.layoutRevision
            const items = [moveCard, historyCard, lineCard, evaluationRail]
            for (let i = 0; i < threatTags.count; i++)
                items.push(threatTags.itemAt(i))
            return items
        }
    }

    Rectangle {
        id: lineCard
        readonly property bool below: hud.height - hud.boardY - hud.boardHeight >= height + 8
        readonly property bool above: !below && hud.boardY >= height + 8
        readonly property bool roomOnRight: hud.width - hud.boardX - hud.boardWidth
            >= hud.boardX && hud.width - hud.boardX - hud.boardWidth >= width + 8
        readonly property bool roomOnLeft: hud.boardX >= width + 8
        readonly property bool fits: below || above || roomOnRight || roomOnLeft
        visible: hud.suggesting && hud.boardKnown && hud.engineLine.length > 0 && fits
        x: below || above ? Math.max(4, Math.min(hud.width - width - 4, hud.boardX + (hud.boardWidth - width) / 2))
            : roomOnRight ? hud.boardX + hud.boardWidth + 8 : hud.boardX - width - 8
        y: below ? hud.boardY + hud.boardHeight + 7 : above ? hud.boardY - height - 7
            : hud.boardY + hud.boardHeight - height
        width: lineContent.implicitWidth + 24
        height: lineContent.implicitHeight + 14
        radius: 8
        color: "#f7191a20"
        border.color: "#4d505b"
        Column {
            id: lineContent
            anchors.centerIn: parent
            spacing: 4
            Text {
                text: "Engine line · forced replies"
                color: "#adb0bd"
                font.pixelSize: 11
            }
            Row {
                spacing: 10
                Repeater {
                    model: hud.engineLine
                    delegate: Text {
                        required property int index
                        required property string modelData
                        text: (index % 2 === 0 ? "Opp " : "You ") + modelData
                        color: index % 2 === 0 ? "#bdbfca" : "#f4f4f5"
                        font.pixelSize: 12
                        font.family: "JetBrains Mono"
                    }
                }
            }
        }
    }

    component MoveSquare: Rectangle {
        required property color ink
        required property bool destination
        property bool primary: false
        radius: Math.min(8, Math.min(width, height) * 0.12)
        antialiasing: true
        color: destination ? Qt.alpha(ink, primary ? 0.30 : 0.14) : "transparent"
        border.width: primary && destination ? 3 : destination ? 2 : 1
        border.color: Qt.alpha(ink, primary ? 1 : destination ? 0.76 : 0.48)

        Rectangle {
            anchors.fill: parent
            anchors.margins: 3
            radius: Math.max(0, parent.radius - 2)
            color: "transparent"
            border.color: hud.primaryOutline
            visible: parent.primary && parent.destination
        }
    }

    MoveSquare {
        visible: hud.hasReply
        readonly property point center: visible
            ? hud.squareCenter(hud.opponentReply[2]) : Qt.point(0, 0)
        width: Math.max(0, hud.boardWidth / 8 - 8)
        height: Math.max(0, hud.boardHeight / 8 - 8)
        x: center.x - width / 2
        y: center.y - height / 2
        ink: hud.replyAccent
        destination: true
    }

    Item {
        id: replyArrow
        visible: hud.hasReply
        opacity: 0.8
        readonly property point from: visible ? hud.squareCenter(hud.opponentReply[1]) : Qt.point(0, 0)
        readonly property point to: visible ? hud.squareCenter(hud.opponentReply[2]) : Qt.point(0, 0)
        readonly property real dx: to.x - from.x
        readonly property real dy: to.y - from.y
        readonly property real cell: Math.min(hud.boardWidth, hud.boardHeight) / 8
        readonly property real tail: cell * 0.20
        readonly property real tip: width - cell * 0.24
        readonly property real offset: -Math.min(8, cell * 0.12)
        x: from.x
        y: from.y
        width: Math.hypot(dx, dy)
        transformOrigin: Item.TopLeft
        rotation: Math.atan2(dy, dx) * 180 / Math.PI
        z: 1

        Shape {
            ShapePath {
                fillColor: "transparent"
                strokeColor: hud.replyAccent
                strokeWidth: 3
                capStyle: ShapePath.RoundCap
                joinStyle: ShapePath.RoundJoin
                startX: replyArrow.tail
                startY: replyArrow.offset
                PathLine { x: replyArrow.tip; y: replyArrow.offset }
            }
            ShapePath {
                fillColor: "transparent"
                strokeColor: hud.replyAccent
                strokeWidth: 3
                capStyle: ShapePath.RoundCap
                joinStyle: ShapePath.RoundJoin
                startX: replyArrow.tip - 9
                startY: replyArrow.offset - 6
                PathLine { x: replyArrow.tip; y: replyArrow.offset }
                PathLine { x: replyArrow.tip - 9; y: replyArrow.offset + 6 }
            }
        }

        Rectangle {
            x: replyArrow.tail - width / 2
            y: replyArrow.offset - height / 2
            width: 8
            height: width
            radius: width / 2
            color: hud.replyAccent
        }
    }

    Repeater {
        model: hud.suggesting ? 2 : 0
        delegate: MoveSquare {
            required property int index
            width: Math.max(0, (hud.guide[4] || 0) * arrow.sx - 8)
            height: Math.max(0, (hud.guide[4] || 0) * arrow.sy - 8)
            x: arrow.x + (destination ? arrow.dx : 0) - width / 2
            y: arrow.y + (destination ? arrow.dy : 0) - height / 2
            ink: hud.primaryInk
            primary: true
            z: 2
            destination: index === 1
        }
    }

    Item {
        id: arrow
        visible: hud.suggesting
        z: 2
        readonly property real sx: hud.width / (hud.guide[5] || 1)
        readonly property real sy: hud.height / (hud.guide[6] || 1)
        readonly property real cell: (hud.guide[4] || 0) * Math.min(sx, sy)
        readonly property real dx: ((hud.guide[2] || 0) - (hud.guide[0] || 0)) * sx
        readonly property real dy: ((hud.guide[3] || 0) - (hud.guide[1] || 0)) * sy
        x: (hud.guide[0] || 0) * sx
        y: (hud.guide[1] || 0) * sy
        width: Math.sqrt(dx * dx + dy * dy)
        transformOrigin: Item.TopLeft
        rotation: Math.atan2(dy, dx) * 180 / Math.PI
        MoveArrow {
            span: arrow.width
            cell: arrow.cell
            ink: hud.primaryInk
        }
    }

    component MoveArrow: Shape {
        id: arrowShape
        required property real span
        required property real cell
        required property color ink
        readonly property real shaft: Math.max(2.6, Math.min(5, cell * 0.065))
        readonly property real tail: cell * 0.24
        readonly property real tip: span
        readonly property real nose: Math.max(1.4, Math.min(2.7, cell * 0.034))
        readonly property real head: Math.max(7, Math.min(13, cell * 0.17))
        readonly property real neck: tip - head * 1.65
        readonly property real center: arrowShape.head + 3
        y: -center
        width: arrowShape.span + 2
        height: center * 2
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: hud.primaryOutline
            strokeWidth: 1.5
            joinStyle: ShapePath.RoundJoin
            fillColor: arrowShape.ink
            PathSvg {
                path: {
                    const c = arrowShape.center, w = arrowShape.shaft, r = arrowShape.nose
                    const start = arrowShape.tail + w, neck = arrowShape.neck
                    const h = arrowShape.head, tip = arrowShape.tip
                    return [
                        "M", start, c - w,
                        "L", neck - r, c - w,
                        "Q", neck, c - w, neck, c - w - r,
                        "L", neck, c - h + r,
                        "Q", neck, c - h, neck + r, c - h + r / 3,
                        "L", tip - r, c - r,
                        "Q", tip + r / 3, c, tip - r, c + r,
                        "L", neck + r, c + h - r / 3,
                        "Q", neck, c + h, neck, c + h - r,
                        "L", neck, c + w + r,
                        "Q", neck, c + w, neck - r, c + w,
                        "L", start, c + w,
                        "A", w, w, 0, 0, 1, start, c - w,
                        "Z"
                    ].join(" ")
                }
            }
        }
    }

    GuideTag {
        id: moveCard
        visible: hud.suggesting
        caption: hud.guidePromotion ? "Promote to " + hud.guidePromotion : hud.guideComment ? "Your move" : ""
        target: Qt.point(arrow.x + arrow.dx, arrow.y + arrow.dy)
        cell: arrow.cell
        label: hud.guideComment || (hud.guidePromotion ? "Choose promotion piece" : "Your move")
        ink: hud.moveAccent
        preferBelow: arrow.dy > 0 || (hud.boardKnown && hud.threats.some(function(threat) {
            const from = hud.squareCenter(threat[1])
            const to = hud.squareCenter(threat[2])
            return Math.abs(from.x - target.x) < cell / 2 && Math.abs(from.y - target.y) < cell / 2
                && to.y < target.y - cell / 2
        }))
        obstacles: [historyCard, evaluationRail, lineCard]
    }

    Rectangle {
        id: historyCard
        anchors.top: parent.top
        anchors.right: parent.right
        width: 360
        height: content.implicitHeight + 32
        anchors.topMargin: 24
        anchors.rightMargin: 24
        radius: 12
        color: "#fa121514"
        border.color: "#343b37"

        Column {
            id: content
            x: 16
            y: 16
            width: parent.width - 32
            spacing: 8

            Text {
                text: "●  Kil’s LACB4U  ·  " + (hud.guideMode ? "Guide" : "Auto")
                color: "#b4dfa2"
                font.pixelSize: 11
                font.bold: true
                font.family: "Inter"
            }
            Row {
                width: parent.width
                spacing: 10
                MoveSide {
                    id: currentSideBadge
                    visible: side.length > 0
                    side: hud.currentSide
                    anchors.verticalCenter: parent.verticalCenter
                }
                Text {
                    width: !currentSideBadge.visible ? parent.width : Math.min(96, parent.width
                                    - (currentSideBadge.visible ? currentSideBadge.width + parent.spacing : 0)
                                    - (currentBadge.visible ? currentBadge.width + parent.spacing : 0))
                    text: hud.headline
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: "#f4f4f4"
                    font.pixelSize: 17
                    font.bold: true
                }
                Rating {
                    id: currentBadge
                    visible: rating.length > 0
                    rating: hud.currentRating
                    icon: hud.currentIcon
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            Text {
                visible: !hud.guideMode && hud.currentSide === "Chust" && text.length > 0
                width: parent.width
                wrapMode: Text.Wrap
                text: hud.autoComment
                textFormat: Text.PlainText
                color: hud.tacticColor(text)
                font.family: "Inter"
                font.pixelSize: 14
                font.weight: Font.DemiBold
            }
            Text {
                width: parent.width
                visible: hud.detail.length > 0
                text: hud.detail
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: hud.suggesting ? "#b4dfa2" : "#b3b3b3"
                font.pixelSize: 12
            }
            Column {
                visible: !hud.compact && hud.recentMoves.length > 0
                width: parent.width
                spacing: 8
                Text {
                    text: "Recent moves"
                    color: "#b3b3b3"
                    font.pixelSize: 11
                    font.family: "Inter"
                }
                Repeater {
                    model: hud.recentMoves
                    delegate: Row {
                        id: previous
                        required property var modelData
                        spacing: 10
                        MoveSide {
                            side: previous.modelData.side
                        }
                        Text {
                            width: 96
                            anchors.verticalCenter: parent.verticalCenter
                            text: previous.modelData.notation
                            textFormat: Text.PlainText
                            color: "#f4f4f4"
                            font.pixelSize: 13
                        }
                        Rating {
                            rating: previous.modelData.rating
                            icon: previous.modelData.icon
                        }
                    }
                }
            }
        }
    }
}
