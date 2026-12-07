#include <iostream>
#include <vector>
#include <string>
#include <cmath>
#include <algorithm>
#include <iomanip>

using namespace std;

const double LN6_400 = log(6.0) / 400.0;

double f_correction(int n) {
    double num = (0.81 * (1.0 - pow(0.81, n))) / 0.19;
    double den = (0.9 * (1.0 - pow(0.9, n))) / 0.10;
    double f_n = sqrt(num) / den;
    double f_inf = sqrt(0.81 / 0.19) / 9.0;
    return (f_n - f_inf) / (sqrt(0.81) / 0.9 - f_inf) * 1200.0;
}

int calc_rating(const vector<double>& perfs) {
    int n = perfs.size();
    if (n == 0) return 0;
    double num = 0.0, den = 0.0, w = 0.9;
    for (int i = n - 1; i >= 0; --i) {
        num += pow(2.0, perfs[i] / 800.0) * w;
        den += w;
        w *= 0.9;
    }
    double raw = 800.0 * log2(num / den) - f_correction(n);
    if (raw < 400.0) {
        raw = 400.0 * exp((raw - 400.0) / 400.0);
    }
    return (int)round(raw);
}

double calc_aperf(const vector<double>& perfs, double def_a) {
    if (perfs.empty()) return def_a;
    double num = 0.0, den = 0.0, w = 0.9;
    for (int i = (int)perfs.size() - 1; i >= 0; --i) {
        num += perfs[i] * w;
        den += w;
        w *= 0.9;
    }
    return num / den;
}

pair<int, double> calc_perf(const vector<double>& inv_a, double target_rank, int cap) {
    double low = -2000.0, high = 6000.0;
    int n = inv_a.size();
    for (int iter = 0; iter < 42; ++iter) {
        double mid = (low + high) * 0.5;
        double exp_mid = exp(mid * LN6_400);
        double expected = 0.5;
        for (int i = 0; i < n; ++i) {
            expected += 1.0 / (1.0 + exp_mid * inv_a[i]);
        }
        if (expected > target_rank) low = mid;
        else high = mid;
    }
    return {min((int)round(low), cap), low};
}

struct Entry {
    int uid_idx;
    int old_rank;
    int old_perf;
    int old_rate;
};

struct HistoryItem {
    int contest_idx;
    int old_rank;
    double new_rank;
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

    vector<string> user_names(num_users);
    vector<vector<double>> user_perfs(num_users);
    vector<int> user_latest_old_rate(num_users, 0);
    vector<vector<HistoryItem>> user_history(num_users);

    for (int i = 0; i < num_users; ++i) {
        int init_old_r;
        cin >> user_names[i] >> init_old_r;
        if (init_old_r > 0) user_perfs[i].push_back((double)init_old_r);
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
            double a = calc_aperf(user_perfs[entries[i].uid_idx], def_aperf);
            inv_a[i] = exp(-a * LN6_400);
        }

        int idx = 0;
        while (idx < m) {
            int end = idx;
            while (end + 1 < m && entries[end + 1].old_rank == entries[idx].old_rank) {
                ++end;
            }
            double new_rank = (idx + 1 + end + 1) / 2.0;
            auto [disp_perf, true_perf] = calc_perf(inv_a, new_rank, cap);

            for (int k = idx; k <= end; ++k) {
                int u = entries[k].uid_idx;
                user_perfs[u].push_back(true_perf);
                int new_rate = calc_rating(user_perfs[u]);
                user_latest_old_rate[u] = entries[k].old_rate;
                user_history[u].push_back({
                    c, entries[k].old_rank, new_rank,
                    entries[k].old_perf, disp_perf,
                    entries[k].old_rate, new_rate
                });
            }
            idx = end + 1;
        }
    }

    // JSON出力
    cout << "{\"users\":{";
    bool first_u = true;
    for (int u = 0; u < num_users; ++u) {
        if (user_history[u].empty()) continue;
        if (!first_u) cout << ",";
        first_u = false;
        cout << "\"" << user_names[u] << "\":{"
             << "\"old_rating\":" << user_latest_old_rate[u] << ","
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
