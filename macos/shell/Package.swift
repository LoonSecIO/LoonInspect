// swift-tools-version:6.2
// The LoonInspect.app shell: a window around the backend's own UI, and the supervisor that
// starts and stops the embedded Postgres and the backend. Built by macos/scripts/build-app.sh.
//
// Its one dependency is Sparkle 2 (#1074), from the project's own repository, at one exact
// release. Sparkle's package is a binary target: the tag's Package.swift names a zip on the
// project's release and that zip's checksum, SwiftPM refuses a file that does not match, and
// Package.resolved pins the tag's commit. build-app.sh puts the framework in Contents/Frameworks
// and signs it as this build. To move the pin, change the version here, run
// `swift package --package-path macos/shell resolve`, and commit Package.resolved with it.
//
// The platform is the oldest macOS the app runs on, macOS 26 (#1113: 26 and 27 are supported). It is
// the LSMinimumSystemVersion in Info.plist, and build-app.sh refuses a shell built for any other.
// `.v26` needs tools version 6.2, which would also make Swift 6 the language mode; the shell is
// written and tested in Swift 5's, and `swiftLanguageModes` keeps it there.
import PackageDescription

let package = Package(
    name: "LoonInspectShell",
    platforms: [.macOS(.v26)],
    dependencies: [
        .package(url: "https://github.com/sparkle-project/Sparkle", exact: "2.10.1")
    ],
    targets: [
        .executableTarget(
            name: "LoonInspect",
            dependencies: [.product(name: "Sparkle", package: "Sparkle")],
            path: "Sources/LoonInspect",
            // SwiftPM gives an executable the run path @loader_path only, which is Contents/MacOS.
            // The framework is in Contents/Frameworks, one directory up; build-app.sh fails if
            // this run path is missing, since the app would then not open at all.
            linkerSettings: [.unsafeFlags(["-Xlinker", "-rpath", "-Xlinker", "@executable_path/../Frameworks"])]
        )
    ],
    swiftLanguageModes: [.v5]
)
