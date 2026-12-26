// Throttler.h
// ============================================================================
// [归档参考 · 当前未接入构建] 2026-12-27 分层梳理标注：
// 仅被同为孤岛的 VisibleCheck.h 引用，无编译单元使用；Throttler.cpp 也未加入
// build.cmd 的 MATHSRC，头与实现可能已不同步。保留作限流参考，勿在新代码依赖。
// ============================================================================

#ifndef THROTTLER_H
#define THROTTLER_H

#include <unordered_map>
#include <chrono>
#include <functional>
#include <mutex>
#include <Windows.h>

class Throttler {
public:
	Throttler();

	void executeTask(std::string taskName, std::chrono::duration<double> interval, std::function<void()> task);
	void executeTaskWithSleep(std::string taskName, std::chrono::microseconds interval, std::function<void()> task);

private:
	std::unordered_map<std::string, std::chrono::steady_clock::time_point> lastExecuted_;
	std::mutex mutex_;

	std::unordered_map<std::string, LARGE_INTEGER> lastExecuted__;
};

#endif // THROTTLER_H
