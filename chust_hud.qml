import QtQuick
import QtQuick.Window
import QtQuick.Shapes
import org.kde.layershell as LayerShell

Window {
    id: hud
    property bool guideMode: false
    property var guide: []
    property string guideComment: ""
    property string autoComment: ""
    readonly property bool suggesting: guide.length === 7
    readonly property color moveAccent: tacticColor(guideComment)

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

    width: guideMode ? Screen.width : 384
    height: guideMode ? Screen.height : content.implicitHeight + 56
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

    Repeater {
        model: hud.suggesting ? 2 : 0
        delegate: Rectangle {
            id: square
            required property int index
            readonly property bool destination: index === 1
            width: Math.max(0, (hud.guide[4] || 0) * arrow.sx - 8)
            height: Math.max(0, (hud.guide[4] || 0) * arrow.sy - 8)
            x: arrow.x + (destination ? arrow.dx : 0) - width / 2
            y: arrow.y + (destination ? arrow.dy : 0) - height / 2
            radius: Math.min(8, arrow.cell * 0.11)
            antialiasing: true
            color: destination ? Qt.alpha(hud.moveAccent, 0.14) : "transparent"
            border.width: destination ? 2 : 1
            border.color: Qt.alpha(hud.moveAccent, destination ? 0.76 : 0.48)
        }
    }

    Item {
        id: arrow
        visible: hud.suggesting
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
        readonly property real shaft: Math.max(1.8, Math.min(3.4, cell * 0.045))
        readonly property real tail: cell * 0.24
        readonly property real tip: width
        readonly property real nose: Math.max(1.4, Math.min(2.7, cell * 0.034))
        readonly property real head: Math.max(7, Math.min(13, cell * 0.17))
        readonly property real neck: tip - head * 1.65

        Shape {
            id: arrowShape
            readonly property real center: arrow.head + 3
            y: -center
            width: arrow.width + 2
            height: center * 2
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: "#ad111217"
                strokeWidth: 1.35
                joinStyle: ShapePath.RoundJoin
                fillColor: hud.moveAccent
                PathSvg {
                    path: {
                        const c = arrowShape.center, w = arrow.shaft, r = arrow.nose
                        const start = arrow.tail + w, neck = arrow.neck
                        const h = arrow.head, tip = arrow.tip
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
    }

    Rectangle {
        id: comment
        visible: hud.suggesting && hud.guideComment.length > 0
        readonly property real targetX: arrow.x + arrow.dx
        readonly property real targetY: arrow.y + arrow.dy
        readonly property real topEdge: targetY - arrow.cell / 2
        readonly property bool below: topEdge < height + 12
        // Leave a downward arrow clear where it crosses the square's top edge.
        readonly property real offset: arrow.dy > 0 && !below
            ? (arrow.dx >= 0 ? 1 : -1) * (width / 2 + arrow.cell * 0.12) : 0
        width: Math.min(hud.width - 12, commentText.implicitWidth + 28, 296)
        height: commentText.implicitHeight + 12
        x: Math.max(6, Math.min(hud.width - width - 6, targetX - width / 2 + offset))
        y: below ? targetY + arrow.cell / 2 + 6 : topEdge - height - 6
        radius: 8
        color: "#fa1c1c1f"
        border.color: Qt.alpha(hud.moveAccent, 0.38)
        Rectangle {
            x: 8
            anchors.verticalCenter: parent.verticalCenter
            width: 3
            height: Math.min(14, parent.height - 10)
            radius: 1.5
            color: hud.moveAccent
        }
        Text {
            id: commentText
            anchors.verticalCenter: parent.verticalCenter
            x: 17
            width: parent.width - 28
            wrapMode: Text.Wrap
            text: hud.guideComment
            textFormat: Text.PlainText
            font.family: "Inter"
            font.pixelSize: Math.round(Math.max(12, Math.min(16, arrow.cell * 0.18)))
            font.weight: Font.DemiBold
            color: hud.moveAccent
        }
    }

    Rectangle {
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
                text: "●  Kil’s LACB4U"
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
