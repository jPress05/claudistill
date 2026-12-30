import Foundation

enum SessionKind: String, Codable, Hashable {
    case main
    case btw
    case sideTask = "side_task"

    var label: String {
        switch self {
        case .main: return "Main"
        case .btw: return "btw"
        case .sideTask: return "Side Task"
        }
    }

    var fullLabel: String {
        switch self {
        case .main: return "Main Session"
        case .btw: return "Side Session (btw)"
        case .sideTask: return "Side Session (Task)"
        }
    }
}

enum SessionSource: String, Codable, Hashable {
    case desktop
    case cli
    case cowork

    var label: String {
        switch self {
        case .desktop: return "Claude Code"
        case .cli: return "Claude CLI"
        case .cowork: return "Claude Cowork"
        }
    }

    var iconName: String {
        switch self {
        case .desktop: return "desktopcomputer"
        case .cli: return "terminal"
        case .cowork: return "sparkles"
        }
    }
}

struct SessionRecord: Identifiable, Codable, Hashable {
    let id: String
    let cliSessionId: String
    let title: String
    let projectKey: String
    let projectName: String
    let projectPath: String
    let isScratch: Bool
    let createdAt: TimeInterval
    let lastActivityAt: TimeInterval
    let sessionKind: SessionKind
    let isSideSession: Bool
    let parentSessionId: String?
    let parentTitle: String?
    let isArchived: Bool
    let isStarred: Bool
    let source: SessionSource
    let model: String?
    let jsonlPath: String
    let fileSizeBytes: Int
    let messageCount: Int
    let userCount: Int
    let assistantCount: Int
    let preview: String

    func date(for basis: DateBasis) -> Date {
        switch basis {
        case .lastActivity:
            return Date(timeIntervalSince1970: lastActivityAt)
        case .created:
            return Date(timeIntervalSince1970: createdAt)
        }
    }

    func formattedDisplayTitle(dateBasis: DateBasis) -> String {
        let dateStr = DateFormatters.ddMMyyyy.string(from: date(for: dateBasis))
        return "\(title) (\(dateStr))"
    }

    var formattedFileSize: String {
        ByteCountFormatter.string(fromByteCount: Int64(fileSizeBytes), countStyle: .file)
    }
}

struct SessionListResponse: Codable {
    let sessions: [SessionRecord]
    let count: Int
    let generatedAt: TimeInterval
}

struct ConversationMessage: Identifiable, Codable, Hashable {
    var id: String { "\(index)-\(role)-\(timestamp)" }
    var index: Int = 0
    let role: String
    let content: String
    let timestamp: String

    private enum CodingKeys: String, CodingKey {
        case role, content, timestamp
    }
}

struct PreviewResponse: Codable {
    let jsonlPath: String?
    let detailed: Bool?
    let messageCount: Int?
    let userCount: Int?
    let assistantCount: Int?
    let toolCount: Int?
    let messages: [ConversationMessage]
    let error: String?
}

struct ExportedItem: Codable, Hashable {
    let id: String?
    let title: String
    let path: String
    let mapPath: String?
    let messageCount: Int
}

struct ExportResponse: Codable {
    let outputDir: String?
    let exported: [ExportedItem]
    let skipped: [String]
    let errors: [String]
    let error: String?
}

struct SearchMatch: Codable, Hashable {
    let id: String
    let title: String
}

struct SearchResponse: Codable {
    let query: String
    let matches: [SearchMatch]
}

enum SidebarSelection: Hashable {
    case all
    case main
    case side
    case starred
    case project(String)
}

enum SessionScopeFilter: String, CaseIterable, Identifiable {
    case all = "All"
    case main = "Main"
    case side = "Side"

    var id: String { rawValue }
}

enum SortField: String, CaseIterable, Identifiable {
    case lastActivity = "Last Activity"
    case created = "Created Date"
    case title = "Title"
    case messageCount = "Message Count"

    var id: String { rawValue }

    var isDateBased: Bool {
        self == .lastActivity || self == .created
    }
}

enum DateBasis: String, CaseIterable, Identifiable {
    case lastActivity = "lastActivityAt"
    case created = "createdAt"

    var id: String { rawValue }

    var label: String {
        switch self {
        case .lastActivity: return "Last Activity Date"
        case .created: return "Created Date"
        }
    }
}

enum ExportFormat: String, CaseIterable, Identifiable {
    case markdown
    case html
    case json

    var id: String { rawValue }

    var label: String {
        switch self {
        case .markdown: return "Markdown"
        case .html: return "HTML"
        case .json: return "JSON"
        }
    }

    var fileExtension: String {
        switch self {
        case .markdown: return "md"
        case .html: return "html"
        case .json: return "json"
        }
    }
}

enum StructureMapFormat: String, CaseIterable, Identifiable {
    case markdown
    case json

    var id: String { rawValue }

    var label: String {
        switch self {
        case .markdown: return "Markdown"
        case .json: return "JSON"
        }
    }
}

enum StructureMapLocation: String, CaseIterable, Identifiable {
    case besideTranscript
    case mapsSubfolder

    var id: String { rawValue }

    var label: String {
        switch self {
        case .besideTranscript: return "Beside Transcript"
        case .mapsSubfolder: return "In \"Maps\" Subfolder"
        }
    }
}

struct ProjectGroup: Identifiable, Hashable {
    let id: String
    let name: String
    let path: String
    let isScratch: Bool
    let totalCount: Int
    let mainCount: Int
    let sideCount: Int
    let latestActivity: TimeInterval
}

struct DisplayRow: Identifiable, Hashable {
    let id: String
    let session: SessionRecord
    let isIndentedChild: Bool
    let childCount: Int
    let isExpanded: Bool
}

struct DateSectionGroup: Identifiable, Hashable {
    let id: String
    let title: String
    let rows: [DisplayRow]
}

struct ExportBanner: Equatable {
    let message: String
    let isError: Bool
    let revealURL: URL?
}

enum DateFormatters {
    static let ddMMyyyy: DateFormatter = {
        let df = DateFormatter()
        df.dateFormat = "dd_MM_yyyy"
        df.locale = Locale(identifier: "en_US_POSIX")
        return df
    }()

    static let monthYear: DateFormatter = {
        let df = DateFormatter()
        df.dateFormat = "MMMM yyyy"
        return df
    }()

    static let shortTime: DateFormatter = {
        let df = DateFormatter()
        df.timeStyle = .short
        df.dateStyle = .none
        return df
    }()

    static let mediumDateTime: DateFormatter = {
        let df = DateFormatter()
        df.dateStyle = .medium
        df.timeStyle = .short
        return df
    }()

    static let relative: RelativeDateTimeFormatter = {
        let rf = RelativeDateTimeFormatter()
        rf.unitsStyle = .abbreviated
        return rf
    }()

    static let iso8601WithFractional: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()

    static let iso8601Basic: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        return f
    }()

    static func formatMessageTimestamp(_ raw: String) -> String? {
        guard !raw.isEmpty else { return nil }
        if let d = iso8601WithFractional.date(from: raw) ?? iso8601Basic.date(from: raw) {
            return shortTime.string(from: d)
        }
        return nil
    }
}
