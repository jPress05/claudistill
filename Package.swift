// swift-tools-version: 5.10
import PackageDescription

let package = Package(
    name: "ClaudeSessionExtractor",
    platforms: [
        .macOS(.v14)
    ],
    products: [
        .executable(
            name: "ClaudeSessionExtractor",
            targets: ["ClaudeSessionExtractor"]
        )
    ],
    targets: [
        .executableTarget(
            name: "ClaudeSessionExtractor",
            path: "Sources/ClaudeSessionExtractor"
        )
    ]
)
