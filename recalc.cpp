#include <iostream>
#include <vector>
#include <string>
#include <cmath>
#include <algorithm>

using namespace std;

const double LN6_400 = log(6.0) / 400.0;

double f_correction(int n) {
    if (n <= 0) return 1200.0;
    double num = (0.81 * (1.0 - pow(0.81, n))) / 0.19;
    double den = (0.9 * (1.0 - pow(0.9, n))) / 0.10;
    double f_n = sqrt(num) / den;
    double f_inf = sqrt(0.81 / 0.19) / 9.0;
    return (f_n - f_inf) / (sqrt(0.81) / 0.9 - f_inf) * 1200.0;
}

double calc_perf_capped(const vector<double>& inv_a, double avg_rank, int cap) {
    double low = -2000.0, high = (double)cap + 1000.0;
    int n = inv_a.size();
    for (int iter = 0; iter < 45; ++iter) {
        double mid = (low + high) * 0.5;
        double exp_mid = exp(mid * LN6_400);
        double expected = 0.5;
        for (int i = 0; i < n; ++i) {
            expected += 1.0 / (1.0 + exp_mid * inv_a[i]);
        }
        if (expected > avg_rank) low = mid;
        else high = mid;
    }
    // カンスト上限で必ず頭打ちにする（超えていてもそれ以上にはしない）
    return min(low, (double)cap);
}

struct UserState {
    string name;
    int count = 0;
    double rate_num = 0.0;
    double rate_den = 0.0;
    double aperf_num = 0.0;
    int latest_old_rate = 0;
};

struct Entry {
    int uid_idx;
    int old_rank;
    int old_perf;
    int old_rate;
};

struct HistoryItem {
    int contest_idx;
    int old_rank;
    int new_rank;
    int old_perf;
    int new_perf;
    int old_rate;
    int new_rate;
};

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    int num_users, num_contests;
    if (!(cin >> num_users >> num_contests)) return 0;

    vector<UserState> users(num_users);
    vector<vector<HistoryItem>> user_history(num_users);

    for (int i = 0; i < num_users; ++i) {
        cin >> users[i].name >> users[i].count >> users[i].rate_num >> users[i].rate_den >> users[i].aperf_num;
    }

    vector<string> contest_names(num_contests);
    for (int c = 0; c < num_contests; ++c) {
        double def_aperf;
        int cap, m;
        cin >> contest_names[c] >> def_aperf >> cap >> m;
        vector<Entry> entries(m);
        for (int i = 0; i < m; ++i) {
            cin >> entries[i].uid_idx >> entries[i].old_rank >> entries[i].old_perf >> entries[i].old_rate;
        }
        if (m == 0) continue;

        vector<double> inv_a(m);
        for (int i = 0; i < m; ++i) {
            const auto& u = users[entries[i].uid_idx];
            double a = (u.count == 0) ? def_aperf : (u.aperf_num / u.rate_den);
            inv_a[i] = exp(-a * LN6_400);
        }

        int idx = 0;
        while (idx < m) {
            int end = idx;
            while (end + 1 < m && entries[end + 1].old_rank == entries[idx].old_rank) {
                ++end;
            }
            // 表示用順位は同点タイの先頭整数順位 (1, 2, 2, 4...)
            int disp_rank = idx + 1;
            // 計算用順位は同点の平均順位
            double avg_rank = (idx + 1 + end + 1) / 2.0;

            // カンスト適用済みのパフォーマンスを取得
            double capped_perf = calc_perf_capped(inv_a, avg_rank, cap);
            int disp_perf = min((int)round(capped_perf), cap);

            for (int k = idx; k <= end; ++k) {
                int uidx = entries[k].uid_idx;
                auto& u = users[uidx];

                // レート計算・APERF計算ともにカンスト適用済みの値を使用
                u.count += 1;
                u.rate_num = 0.9 * (u.rate_num + pow(2.0, capped_perf / 800.0));
                u.rate_den = 0.9 * (u.rate_den + 1.0);
                u.aperf_num = 0.9 * (u.aperf_num + capped_perf);

                double raw_rate = 800.0 * log2(u.rate_num / u.rate_den) - f_correction(u.count);
                if (raw_rate < 400.0) {
                    raw_rate = 400.0 * exp((raw_rate - 400.0) / 400.0);
                }
                int new_rate = (int)round(raw_rate);

                u.latest_old_rate = entries[k].old_rate;
                user_history[uidx].push_back({
                    c, entries[k].old_rank, disp_rank,
                    entries[k].old_perf, disp_perf,
                    entries[k].old_rate, new_rate
                });
            }
            idx = end + 1;
        }
    }

    cout << "{\"users\":{";
    bool first_u = true;
    for (int u = 0; u < num_users; ++u) {
        if (user_history[u].empty()) continue;
        if (!first_u) cout << ",";
        first_u = false;
        cout << "\"" << users[u].name << "\":{"
             << "\"old_rating\":" << users[u].latest_old_rate << ","
             << "\"new_rating\":" << user_history[u].back().new_rate << ","
             << "\"history\":[";
        for (size_t j = 0; j < user_history[u].size(); ++j) {
            if (j > 0) cout << ",";
            const auto& h = user_history[u][j];
            cout << "{\"contest\":\"" << contest_names[h.contest_idx] << "\","
                 << "\"old_rank\":" << h.old_rank << ","
                 << "\"new_rank\":" << h.new_rank << ","
                 << "\"old_perf\":" << h.old_perf << ","
                 << "\"new_perf\":" << h.new_perf << ","
                 << "\"old_rate\":" << h.old_rate << ","
                 << "\"new_rate\":" << h.new_rate << "}";
        }
        cout << "]}";
    }
    cout << "}}\n";
    return 0;
}
