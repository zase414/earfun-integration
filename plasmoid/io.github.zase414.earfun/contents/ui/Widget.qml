// The tray widget itself, loaded by main.qml. Talks to the earfun service
// (io.github.zase414.EarFun on the session bus).
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PlasmaComponents3
import org.kde.plasma.extras as PlasmaExtras
import org.kde.kirigami as Kirigami
import org.kde.plasma.workspace.dbus as DBus

Item {
    id: root

    // Read by main.qml, which hands them to Plasma.
    property bool expanded: false
    readonly property string icon: st.game ? "audio-headset-symbolic" : "audio-headphones-symbolic"
    readonly property int status: up && st.connected ? PlasmaCore.Types.ActiveStatus : PlasmaCore.Types.PassiveStatus
    readonly property string toolTip: st.busy ? st.busy : battery() + (st.game ? "\n" + i18n("Game mode on") : "")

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
                root.draft = null
                root.rebindSliders()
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
            if (registered)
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

    // The EQ as the buds' sliders see it: positions -10..10 map to these gains in dB.
    readonly property var gainSteps: [-6, -5, -4, -3.5, -3, -2.5, -2, -1.5, -1, -0.5, 0,
                                      0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 5, 6]
    readonly property var bands: ["31", "63", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"]
    readonly property bool custom: st.eq === "custom"
    // What the sliders show: an unsent drag, else what the service last set.
    property var draft: null
    readonly property var shownGains: draft || st.eq_gains || [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    signal rebindSliders()

    function positionOf(gain) {
        let best = 0
        for (let i = 0; i < gainSteps.length; i++)
            if (Math.abs(gainSteps[i] - gain) < Math.abs(gainSteps[best] - gain)) best = i
        return best - 10
    }
    function formatGain(g) { return g > 0 ? "+" + g : g < 0 ? "−" + (-g) : "0" }
    function sendDraft() {
        if (!root.draft) return
        const gains = root.draft
        call("SetEq", [new DBus.string(gains.join(","))], v => {
            apply(v)
            root.draft = null
            root.rebindSliders()
        })
    }

    Timer { id: sendTimer; interval: 400; onTriggered: root.sendDraft() }

    property Component full: PlasmaExtras.Representation {
        Layout.minimumWidth: Kirigami.Units.gridUnit * 18
        Layout.preferredWidth: Kirigami.Units.gridUnit * 20
        Layout.minimumHeight: Kirigami.Units.gridUnit * 20
        collapseMarginsHint: true

        // Like the audio volume applet: tabs on the left, actions on the right.
        header: PlasmaExtras.PlasmoidHeading {
            contentItem: RowLayout {
                spacing: Kirigami.Units.smallSpacing
                PlasmaComponents3.TabBar {
                    id: tabs
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    position: PlasmaComponents3.TabBar.Header
                    PlasmaComponents3.TabButton { text: i18n("Earbuds") }
                    PlasmaComponents3.TabButton { text: i18n("Equalizer") }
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
            anchors.topMargin: 0
            visible: root.up && root.st.connected === true
            spacing: Kirigami.Units.largeSpacing

            StackLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                currentIndex: tabs.currentIndex

                // --- Earbuds: battery and switches ---
                ColumnLayout {
                    spacing: Kirigami.Units.largeSpacing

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

                    Item { Layout.fillHeight: true }
                }

                // --- Equalizer: preset menu and one slider per band ---
                ColumnLayout {
                    spacing: Kirigami.Units.largeSpacing

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Kirigami.Units.largeSpacing
                        PlasmaComponents3.Label { text: i18n("Preset") }
                        PlasmaComponents3.ComboBox {
                            id: presetBox
                            readonly property var choices: root.presets.concat(["custom"])
                            Layout.fillWidth: true
                            // Fixed sizes: Plasma's own ComboBox reports a binding loop otherwise.
                            implicitWidth: Kirigami.Units.gridUnit * 10
                            implicitHeight: sizeRef.implicitHeight
                            enabled: root.ready && !root.pending && root.presets.length > 0
                            model: choices
                            currentIndex: choices.indexOf(root.st.eq)
                            displayText: root.st.eq ? root.st.eq : i18n("Not set here yet")
                            onActivated: index => act("SetEq", [new DBus.string(choices[index])])
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        spacing: 0
                        opacity: root.custom ? 1 : 0.6

                        Repeater {
                            model: root.bands.length
                            delegate: ColumnLayout {
                                id: band
                                required property int index
                                // Equal preferred widths: the ten bands share the row evenly.
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                Layout.fillHeight: true
                                spacing: Kirigami.Units.smallSpacing

                                PlasmaComponents3.Label {
                                    Layout.fillWidth: true  // lets the column stretch
                                    horizontalAlignment: Text.AlignHCenter
                                    font: Kirigami.Theme.smallFont
                                    text: root.formatGain(root.gainSteps[Math.round(slider.value) + 10])
                                }
                                PlasmaComponents3.Slider {
                                    id: slider
                                    Layout.alignment: Qt.AlignHCenter
                                    Layout.fillHeight: true
                                    orientation: Qt.Vertical
                                    from: -10; to: 10; stepSize: 1
                                    snapMode: PlasmaComponents3.Slider.SnapAlways
                                    value: root.positionOf(root.shownGains[band.index])
                                    enabled: root.custom && root.ready
                                    Accessible.name: i18n("%1 Hz", root.bands[band.index])
                                    onMoved: {
                                        const d = root.shownGains.slice()
                                        d[band.index] = root.gainSteps[Math.round(value) + 10]
                                        root.draft = d
                                        sendTimer.restart()
                                    }
                                    Connections {
                                        target: root
                                        function onRebindSliders() {
                                            slider.value = Qt.binding(() => root.positionOf(root.shownGains[band.index]))
                                        }
                                    }
                                }
                                PlasmaComponents3.Label {
                                    Layout.fillWidth: true
                                    horizontalAlignment: Text.AlignHCenter
                                    font: Kirigami.Theme.smallFont
                                    opacity: 0.7
                                    text: root.bands[band.index]
                                }
                            }
                        }
                    }

                    PlasmaComponents3.Label {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        opacity: 0.6
                        font: Kirigami.Theme.smallFont
                        text: root.custom
                            ? i18n("dB per band, sent as you drag. Boosts lower the overall volume so nothing distorts.")
                            : i18n("Choose “custom” to edit the bands.")
                    }
                }
            }

            // Only measured: gives the ComboBox the height of a normal button.
            PlasmaComponents3.Button { id: sizeRef; visible: false; text: "x" }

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
