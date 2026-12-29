// A stable shell around Widget.qml. Plasma caches compiled QML by URL, so a widget that is
// recreated would keep running old code; loading Widget.qml under a new URL each time lets
// `./manage reload` swap in changes by recreating the tray entry, without restarting Plasma.
// Changes to this file itself still need a new login.
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore

PlasmoidItem {
    id: shell

    readonly property Item widget: loader.item

    Loader {
        id: loader
        source: Qt.resolvedUrl("Widget.qml") + "?t=" + Date.now()
        onLoaded: item.expanded = Qt.binding(() => shell.expanded)
    }

    Plasmoid.icon: widget ? widget.icon : "audio-headphones-symbolic"
    Plasmoid.status: widget ? widget.status : PlasmaCore.Types.PassiveStatus
    toolTipMainText: "EarFun Clip 2"
    toolTipSubText: widget ? widget.toolTip : ""
    // Plasma would create the popup in this file's context, where Widget.qml's names don't
    // exist; a Loader creates it in Widget.qml's own context instead.
    fullRepresentation: Item {
        readonly property Item popup: popupLoader.item
        Layout.minimumWidth: popup ? popup.Layout.minimumWidth : 0
        Layout.minimumHeight: popup ? popup.Layout.minimumHeight : 0
        Layout.preferredWidth: popup ? popup.Layout.preferredWidth : -1
        Layout.preferredHeight: popup ? popup.Layout.preferredHeight : -1
        Loader {
            id: popupLoader
            anchors.fill: parent
            sourceComponent: shell.widget ? shell.widget.full : null
        }
    }
}
