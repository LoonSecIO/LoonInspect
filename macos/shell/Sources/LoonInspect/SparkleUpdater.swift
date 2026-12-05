import Foundation
import Sparkle

/// Sparkle 2 behind `InAppUpdating` (#1074), and the only file in the shell that imports it.
///
/// This version embeds the framework and does not start it. It makes no `SPUUpdater`, the object
/// that reads a feed, keeps Sparkle's schedule, writes its keys into the app's preferences and
/// shows its windows, so none of that happens. What it does do is name the embedded Sparkle in
/// `shell.log`, which also shows the framework loaded from `Contents/Frameworks` under the
/// hardened runtime, and say why in-app update is off (`InAppUpdate.offLine`).
@MainActor
final class SparkleUpdater: InAppUpdating {
    private let log: ShellLog

    init(log: ShellLog) {
        self.log = log
    }

    func start() {
        let sparkle = Bundle(for: SPUUpdater.self).object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
        log.info(InAppUpdate.offLine(Bundle.main.infoDictionary ?? [:], sparkle: sparkle))
    }
}
