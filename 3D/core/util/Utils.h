#pragma once

#include <cstdarg>
#include "util/Logger.h"

// #define COLOR_RED     "\033[31m"
// #define COLOR_GREEN   "\033[32m"
// #define COLOR_RESET   "\033[0m"
// #define COLOR_LYELLOW "\033[1;33m"
// #define COLOR_LGREEN  "\033[1;32m"
// #define COLOR_LBLUE   "\033[1;34m"

#define COLOR_RED     ""
#define COLOR_GREEN   ""
#define COLOR_RESET   ""
#define COLOR_LYELLOW ""
#define COLOR_LGREEN  ""
#define COLOR_LBLUE   ""

namespace Utils {
    // 类型：1 = [+] 信息/统计，2/3 = [X] 错误，0 = [-] 调试。
    // 统一收口到 applog（GUI 子系统下无控制台，不再走 std::cout）。
    inline void Log(const int& type, const char* format, ...) {
        va_list args;
        va_start(args, format);
        char buffer[256];
        std::vsnprintf(buffer, sizeof(buffer), format, args);
        va_end(args);

        if (type == 1) {
            applog::Info("[+] %s", buffer);
        }
        else if (type == 2 || type == 3) {
            applog::Error("[X] %s", buffer);
        }
        else {
            applog::Debug("[-] %s", buffer);
        }
    }
}
