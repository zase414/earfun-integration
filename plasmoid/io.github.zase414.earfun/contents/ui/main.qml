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
    function known(v) { return v !== null && v !== undefined }
    // battery-000-symbolic ... battery-100-symbolic, in steps of 10 (Breeze, Papirus).
    function batteryIcon(v) {
        const step = Math.max(0, Math.min(100, Math.round(v / 10) * 10))
        return "battery-" + String(step).padStart(3, "0") + "-symbolic"
    }
    function battery() {
        if (!up) return i18n("Service not running")
        if (!st.connected) return i18n("Not connected")
        let s = i18n("Left %1 · Right %2", pct(st.left), pct(st.right))
        return known(st.case) ? s + " · " + i18n("Case %1", pct(st.case)) : s
    }

    Plasmoid.icon: st.game ? "audio-headset-symbolic" : "audio-headphones-symbolic"
    Plasmoid.status: up && st.connected ? PlasmaCore.Types.ActiveStatus : PlasmaCore.Types.PassiveStatus
    toolTipMainText: "EarFun Clip 2"
    toolTipSubText: st.busy ? st.busy : battery() + (st.game ? "\n" + i18n("Game mode on") : "")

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
        Layout.preferredWidth: Kirigami.Units.gridUnit * 20
        Layout.minimumHeight: Kirigami.Units.gridUnit * 20
        collapseMarginsHint: true

        // Like the audio volume applet: tabs on the left, actions on the right.
        header: PlasmaExtras.PlasmoidHeading {
            contentItem: RowLayout {
                spacing: Kirigami.Units.smallSpacing
                PlasmaComponents3.TabBar {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    position: PlasmaComponents3.TabBar.Header
                    PlasmaComponents3.TabButton { text: i18n("Earbuds") }
                }
                PlasmaComponents3.ToolButton {
                    icon.name: "view-refresh-symbolic"
                    enabled: root.ready && !root.pending
                    onClicked: act("Refresh", [])
                    display: PlasmaComponents3.AbstractButton.IconOnly
                    text: i18n("Read the earbuds again")
                    PlasmaComponents3.ToolTip.text: text
                    PlasmaComponents3.ToolTip.visible: hovered
                    PlasmaComponents3.ToolTip.delay: Kirigami.Units.toolTipDelay
                }
            }
        }

        PlasmaExtras.PlaceholderMessage {
            anchors.centerIn: parent
            width: parent.width - Kirigami.Units.gridUnit * 4
            visible: !root.up || !root.st.connected
            iconName: "audio-headphones-symbolic"
            text: root.up ? i18n("Earbuds not connected") : i18n("The earfun service is not running")
            explanation: root.up ? i18n("Connect them in the Bluetooth applet.")
                                 : i18n("Start it with: systemctl --user start earfun")
        }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: Kirigami.Units.largeSpacing
            visible: root.up && root.st.connected === true
            spacing: Kirigami.Units.largeSpacing

            // Battery: level icon, name, bar, percent.
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Kirigami.Units.mediumSpacing
                Repeater {
                    model: [[i18n("Left"), root.st.left], [i18n("Right"), root.st.right],
                            [i18n("Case"), root.st.case]]
                    delegate: RowLayout {
                        required property var modelData
                        visible: root.known(modelData[1])
                        Layout.fillWidth: true
                        spacing: Kirigami.Units.smallSpacing
                        Kirigami.Icon {
                            source: root.batteryIcon(modelData[1] || 0)
                            Layout.preferredWidth: Kirigami.Units.iconSizes.small
                            Layout.preferredHeight: Kirigami.Units.iconSizes.small
                        }
                        PlasmaComponents3.Label {
                            text: modelData[0]
                            Layout.preferredWidth: Kirigami.Units.gridUnit * 3
                        }
                        PlasmaComponents3.ProgressBar {
                            Layout.fillWidth: true
                            from: 0; to: 100
                            value: modelData[1] || 0
                        }
                        PlasmaComponents3.Label {
                            text: root.pct(modelData[1])
                            Layout.preferredWidth: Kirigami.Units.gridUnit * 2.5
                            horizontalAlignment: Text.AlignRight
                        }
                    }
                }
            }

            Kirigami.Separator { Layout.fillWidth: true }

            // Switches, each with a short line saying what it costs.
            ColumnLayout {
                Layout.fillWidth: true
                spacing: Kirigami.Units.gridUnit * 0.75

                Setting {
                    text: i18n("Game mode")
                    description: root.st.ldac && !root.st.game
                        ? i18n("Lower latency. Turn LDAC off first.")
                        : i18n("Lower latency for games and video.")
                    checked: root.st.game === true
                    enabled: root.ready && !root.pending && !(root.st.ldac && !root.st.game)
                    onToggled: on => act("SetGameMode", [new DBus.bool(on)])
                }
                Setting {
                    text: i18n("Game mode while a game runs")
                    description: i18n("Follows GameMode, then switches back.")
                    checked: root.st.auto_game_mode === true
                    enabled: root.up && !root.pending
                    onToggled: on => act("SetAutoGameMode", [new DBus.bool(on)])
                }
                Setting {
                    text: i18n("LDAC")
                    description: root.st.multipoint && !root.st.ldac
                        ? i18n("Higher quality. Turn multipoint off first.")
                        : i18n("Higher quality. The earbuds restart.")
                    checked: root.st.ldac === true
                    enabled: root.ready && !root.pending && !(root.st.multipoint && !root.st.ldac)
                    onToggled: on => act("SetLdac", [new DBus.bool(on)])
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Kirigami.Units.largeSpacing
                Kirigami.Icon {
                    source: "view-media-equalizer-symbolic"
                    Layout.preferredWidth: Kirigami.Units.iconSizes.small
                    Layout.preferredHeight: Kirigami.Units.iconSizes.small
                }
                PlasmaComponents3.Label { text: i18n("Equalizer") }
                PlasmaComponents3.ComboBox {
                    Layout.fillWidth: true
                    // Fixed sizes: Plasma's own ComboBox reports a binding loop otherwise.
                    implicitWidth: Kirigami.Units.gridUnit * 10
                    implicitHeight: sizeRef.implicitHeight
                    enabled: root.ready && !root.pending && root.presets.length > 0
                    model: root.presets
                    displayText: root.st.eq ? root.st.eq : i18n("Not set here yet")
                    onActivated: index => act("SetEq", [new DBus.string(root.presets[index])])
                }
            }

            // Only measured: gives the ComboBox the height of a normal button.
            PlasmaComponents3.Button { id: sizeRef; visible: false; text: "x" }

            Item { Layout.fillHeight: true }

            PlasmaComponents3.Label {
                Layout.fillWidth: true
                visible: text !== ""
                wrapMode: Text.Wrap
                color: Kirigami.Theme.negativeTextColor
                text: root.failure || root.st.error || ""
            }
            PlasmaComponents3.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                opacity: 0.6
                font: Kirigami.Theme.smallFont
                text: root.st.busy ? root.st.busy + "…"
                    : i18n("%1 · firmware %2", root.st.codec || "?", root.st.firmware || "?")
            }
        }
    }

    // A switch with a dimmer second line under its label.
    component Setting: RowLayout {
        id: setting
        property alias text: label.text
        property alias description: hint.text
        property bool checked
        signal toggled(bool on)
        Layout.fillWidth: true
        spacing: Kirigami.Units.largeSpacing

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 0
            opacity: setting.enabled ? 1 : 0.6
            PlasmaComponents3.Label {
                id: label
                Layout.fillWidth: true
                elide: Text.ElideRight
            }
            PlasmaComponents3.Label {
                id: hint
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                opacity: 0.6
                font: Kirigami.Theme.smallFont
            }
        }
        PlasmaComponents3.Switch {
            checked: setting.checked
            enabled: setting.enabled
            onToggled: {
                setting.toggled(checked)
                // Show what the earbuds report, not the click, if the change fails.
                checked = Qt.binding(() => setting.checked)
            }
            Accessible.name: setting.text
        }
    }
}
