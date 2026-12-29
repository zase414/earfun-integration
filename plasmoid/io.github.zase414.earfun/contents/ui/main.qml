// System tray entry for the earfun service (io.github.zase414.EarFun on the session bus).
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PlasmaComponents3
import org.kde.plasma.extras as PlasmaExtras
import org.kde.kirigami as Kirigami
import org.kde.plasma.workspace.dbus as DBus

PlasmoidItem {
    id: root

    property var st: ({})
    property var presets: []
    property bool pending: false
    property string failure: ""
    readonly property bool up: watcher.registered
    readonly property bool ready: up && st.connected === true && st.link === true && !st.busy

    function pct(v) { return v === null || v === undefined ? "?" : v + "%" }
    function battery() {
        if (!up) return "Service not running"
        if (!st.connected) return "Not connected"
        let s = "L " + pct(st.left) + " · R " + pct(st.right)
        return st.case !== null && st.case !== undefined ? s + " · case " + pct(st.case) : s
    }

    Plasmoid.icon: st.game ? "audio-headset-symbolic" : "audio-headphones-symbolic"
    Plasmoid.status: up && st.connected ? PlasmaCore.Types.ActiveStatus : PlasmaCore.Types.PassiveStatus
    toolTipMainText: "EarFun Clip 2"
    toolTipSubText: st.busy ? st.busy : battery() + (st.game ? "\nGame mode on" : "")

    // D-Bus replies wrap simple values as {value: ...}.
    function unwrap(v) { return v !== null && typeof v === "object" && "value" in v ? v.value : v }

    function call(member, args, onDone) {
        const reply = DBus.SessionBus.asyncCall({
            service: "io.github.zase414.EarFun", path: "/io/github/zase414/EarFun",
            iface: "io.github.zase414.EarFun", member: member, arguments: args || []
        })
        reply.finished.connect(() => {
            if (reply.isError) {
                root.failure = reply.error.message
                root.pending = false
                refresh()
            } else if (onDone) {
                onDone(unwrap(reply.value))
            }
        })
    }

    function apply(json) {
        try { root.st = JSON.parse(json) } catch (e) { console.warn("earfun:", e, json) }
        root.pending = false
    }

    function refresh() {
        if (up) call("GetState", [], apply)
        else root.st = ({})
    }

    function act(member, args) {
        root.failure = ""
        root.pending = true
        call(member, args, apply)
    }

    DBus.DBusServiceWatcher {
        id: watcher
        busType: DBus.BusType.Session
        watchedService: "io.github.zase414.EarFun"
        onRegisteredChanged: {
            refresh()
            if (registered && root.presets.length === 0)
                call("Presets", [], v => { root.presets = Array.from(v).map(unwrap) })
        }
    }

    Timer {
        interval: root.expanded ? 2000 : 20000
        running: root.up
        repeat: true
        triggeredOnStart: true
        onTriggered: refresh()
    }

    onExpandedChanged: if (root.expanded) { root.failure = ""; refresh() }

    fullRepresentation: PlasmaExtras.Representation {
        Layout.minimumWidth: Kirigami.Units.gridUnit * 18
        Layout.minimumHeight: Kirigami.Units.gridUnit * 14
        collapseMarginsHint: true

        header: PlasmaExtras.PlasmoidHeading {
            RowLayout {
                anchors.fill: parent
                Kirigami.Heading {
                    Layout.fillWidth: true
                    level: 1
                    text: "EarFun Clip 2"
                }
                PlasmaComponents3.ToolButton {
                    icon.name: "view-refresh-symbolic"
                    enabled: root.ready && !root.pending
                    onClicked: act("Refresh", [])
                    PlasmaComponents3.ToolTip { text: "Read the earbuds again" }
                }
            }
        }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: Kirigami.Units.largeSpacing
            spacing: Kirigami.Units.smallSpacing

            PlasmaExtras.PlaceholderMessage {
                visible: !root.up || !root.st.connected
                Layout.fillWidth: true
                Layout.fillHeight: true
                iconName: "audio-headphones-symbolic"
                text: root.up ? "Earbuds not connected" : "The earfun service is not running"
                explanation: root.up ? "Connect them in the Bluetooth applet." : "Start it with: ./manage start"
            }

            ColumnLayout {
                visible: root.up && root.st.connected === true
                Layout.fillWidth: true
                spacing: Kirigami.Units.smallSpacing

                Repeater {
                    model: [["Left", root.st.left], ["Right", root.st.right], ["Case", root.st.case]]
                    delegate: RowLayout {
                        required property var modelData
                        visible: modelData[1] !== null && modelData[1] !== undefined
                        Layout.fillWidth: true
                        PlasmaComponents3.Label { text: modelData[0]; Layout.preferredWidth: Kirigami.Units.gridUnit * 3 }
                        PlasmaComponents3.ProgressBar {
                            Layout.fillWidth: true
                            from: 0; to: 100
                            value: modelData[1] || 0
                        }
                        PlasmaComponents3.Label { text: root.pct(modelData[1]); Layout.preferredWidth: Kirigami.Units.gridUnit * 2.5; horizontalAlignment: Text.AlignRight }
                    }
                }

                Kirigami.Separator { Layout.fillWidth: true; Layout.topMargin: Kirigami.Units.smallSpacing }

                PlasmaComponents3.Switch {
                    Layout.fillWidth: true
                    text: "Game mode (low latency)"
                    checked: root.st.game === true
                    enabled: root.ready && !root.pending && !(root.st.ldac && !root.st.game)
                    onToggled: act("SetGameMode", [new DBus.bool(checked)])
                }
                PlasmaComponents3.Switch {
                    Layout.fillWidth: true
                    text: "Turn on while a game runs"
                    checked: root.st.auto_game_mode === true
                    enabled: root.up && !root.pending
                    onToggled: act("SetAutoGameMode", [new DBus.bool(checked)])
                }
                PlasmaComponents3.Switch {
                    Layout.fillWidth: true
                    text: "LDAC (earbuds restart)"
                    checked: root.st.ldac === true
                    enabled: root.ready && !root.pending && !(root.st.multipoint && !root.st.ldac)
                    onToggled: act("SetLdac", [new DBus.bool(checked)])
                }

                RowLayout {
                    Layout.fillWidth: true
                    PlasmaComponents3.Label { text: "EQ" }
                    PlasmaComponents3.ComboBox {
                        Layout.fillWidth: true
                        // Fixed sizes: Plasma's own ComboBox reports a binding loop otherwise.
                        implicitWidth: Kirigami.Units.gridUnit * 10
                        implicitHeight: Kirigami.Units.gridUnit + Kirigami.Units.largeSpacing * 2
                        enabled: root.ready && !root.pending && root.presets.length > 0
                        model: root.presets
                        displayText: root.st.eq ? root.st.eq : "not set here yet"
                        onActivated: index => act("SetEq", [new DBus.string(root.presets[index])])
                    }
                }

                Item { Layout.fillHeight: true }

                PlasmaComponents3.Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    opacity: 0.7
                    font: Kirigami.Theme.smallFont
                    text: {
                        if (root.st.busy) return root.st.busy + "…"
                        let notes = ["Codec " + (root.st.codec || "?"), "firmware " + (root.st.firmware || "?")]
                        if (root.st.ldac && !root.st.game) notes.push("game mode needs LDAC off")
                        if (root.st.multipoint && !root.st.ldac) notes.push("LDAC needs multipoint off")
                        return notes.join(" · ")
                    }
                }
                PlasmaComponents3.Label {
                    Layout.fillWidth: true
                    visible: text !== ""
                    wrapMode: Text.Wrap
                    color: Kirigami.Theme.negativeTextColor
                    text: root.failure || root.st.error || ""
                }
            }
        }
    }
}
