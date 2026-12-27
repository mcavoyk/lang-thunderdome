// The Shop service without its transport: checks messages, calls core and builds replies.
#pragma once

#include <memory>
#include <optional>
#include <string>
#include <string_view>

namespace shop {

struct [[nodiscard]] Status {
    int code = 0;
    std::string_view message = "";
};

inline constexpr Status kOk{};
inline constexpr Status internal(std::string_view message) { return {13, message}; }
inline constexpr Status unimplemented(std::string_view message) { return {12, message}; }
inline constexpr Status resource_exhausted(std::string_view message) { return {8, message}; }

// Bytes in front of every gRPC message: a compression flag and a 32-bit length.
inline constexpr size_t kFrameHeader = 5;

// Streaming replies are made in batches of about this many bytes.
inline constexpr size_t kBatch = 16 * 1024;

// One call. Replies are appended to `replies`, framed and ready to send.
class Call {
public:
    virtual ~Call() = default;
    // Handles the next request message. Anything but OK ends the call.
    virtual Status message(std::string_view data, std::string& replies) = 0;
    // Called after the last message, again and again until it returns the call's final status.
    virtual std::optional<Status> finish(std::string& replies) = 0;
};

// Starts a call, or returns null if there is no such method.
std::unique_ptr<Call> open(std::string_view path);

}  // namespace shop
