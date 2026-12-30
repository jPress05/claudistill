// swift-tools-version: 5.10
import PackageDescription

let package = Package(
    name: "Claudistill",
    platforms: [
        .macOS(.v14)
    ],
    products: [
        .executable(
            name: "Claudistill",
            targets: ["Claudistill"]
        )
    ],
    targets: [
        .executableTarget(
            name: "Claudistill",
            path: "Sources/Claudistill"
        )
    ]
)
