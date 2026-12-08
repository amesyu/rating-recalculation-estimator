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

// 順位 target_rank に対する上限適用前のパフォーマンス
double calc_raw_perf(const vector<double>& inv_a, double target_rank) {
    double low = -4000.0, high = 8000.0;
    int n = inv_a.size();
    for (int iter = 0; iter < 45; ++iter) {
        double mid = (low + high) * 0.5;
        double exp_mid = exp(mid * LN6_400);
        double expected = 0.5;
        for (int i = 0; i < n; ++i) {
            expected += 1.0 / (1.0 + exp_mid * inv_a[i]);
        }
        if (expected > target_rank) low = mid;
        else high = mid;
    }
    return low;
}

struct UserState {
    string name;
    int count = 0;          // ABC430以前からの通算Rated参加回数
    double rate_num = 0.0;  // sum(2^(P_i/800) * 0.9^i)
    double rate_den = 0.0;  // sum(0.9^i)
    double aperf_num = 0.0; // sum(P_i * 0.9^i)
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
    int new_rank;           // 表示用の Rated 内順位（同点は先頭の順位）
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
            // 同点グループは、各順位 (idx+1 .. end+1) のパフォーマンスの平均をとる。
            // 「平均順位で 1 回計算」すると、大人数の同点（主に最下位）で公式より 60〜80 高くなる。
            // 表示用の順位はグループ先頭の順位。
            int display_rank = idx + 1;
            double true_perf = 0.0;
            for (int r = idx + 1; r <= end + 1; ++r) {
                true_perf += calc_raw_perf(inv_a, r);
            }
            true_perf /= (end - idx + 1);
            int disp_perf = min((int)round(true_perf), cap);

            for (int k = idx; k <= end; ++k) {
                int uidx = entries[k].uid_idx;
                auto& u = users[uidx];

                // 漸化式で減衰和をO(1)更新
                // レート: 上限適用後の整数パフォーマンス（公式 history の Performance）
                // APerf : 上限適用前の整数パフォーマンス（公式 history の InnerPerformance）
                double inner_perf = round(true_perf);
                u.count += 1;
                u.rate_num = 0.9 * (u.rate_num + pow(2.0, disp_perf / 800.0));
                u.rate_den = 0.9 * (u.rate_den + 1.0);
                u.aperf_num = 0.9 * (u.aperf_num + inner_perf);

                double raw_rate = 800.0 * log2(u.rate_num / u.rate_den) - f_correction(u.count);
                if (raw_rate < 400.0) {
                    raw_rate = 400.0 * exp((raw_rate - 400.0) / 400.0);
                }
                int new_rate = (int)round(raw_rate);

                u.latest_old_rate = entries[k].old_rate;
                user_history[uidx].push_back({
                    c, entries[k].old_rank, display_rank,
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
