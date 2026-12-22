// C++17 grid kernel. Input from autoroute.py: dimensions, search limits,
// axes, source tree, goal, then one edge mask per cell and a through-via mask.
#include <algorithm>
#include <cmath>
#include <functional>
#include <iostream>
#include <limits>
#include <queue>
#include <stdexcept>
#include <tuple>
#include <vector>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

namespace {
constexpr int free_heading = 8;
constexpr int headings = 9;
constexpr int dx[] = {1,1,0,-1,-1,-1,0,1};
constexpr int dy[] = {0,1,1,1,0,-1,-1,-1};

void check(bool ok) {
    if (!ok) throw std::runtime_error("invalid grid stream");
}

std::vector<double> axis(int n) {
    std::vector<double> a(n);
    for (int i=0; i<n; ++i) {
        std::cin >> a[i];
        check(std::isfinite(a[i]) && (!i || a[i]>a[i-1]));
    }
    return a;
}

std::vector<unsigned char> bytes(int n) {
    std::vector<unsigned char> b(n);
    std::cin.read(reinterpret_cast<char*>(b.data()), n);
    return b;
}

// The same cell reached from two directions has different legal exits
// and bend costs. Never merge their labels or use predecessors as a DSU.
struct Label {
    double cost = std::numeric_limits<double>::infinity();
    int parent = -1;
};

void search() {
    int nx, ny, layers, budget, count, goal;
    double bend, via;
    std::cin >> nx >> ny >> layers >> budget >> bend >> via >> count >> goal;
    check(nx>0 && ny>0 && nx<=10000 && ny<=10000 && layers>=1 && layers<=16);
    int area = nx*ny;
    check(area<=1000000/layers && budget>0 && budget<=9000000);
    int cells = area*layers;
    check(count>0 && count<=cells && goal>=0 && goal<cells);
    check(std::isfinite(bend) && bend>=0 && std::isfinite(via) && via>=0);
    auto x = axis(nx), y = axis(ny);
    std::vector<int> sources(count);
    for (int &s : sources) {
        std::cin >> s;
        check(s>=0 && s<cells);
    }
    check(std::cin.get()=='\n');
    const auto edges = bytes(cells), holes = bytes(area);
    const int gx = goal%nx, gy = goal%area/nx;
    std::vector<Label> labels(cells*headings);
    using Item = std::tuple<double,double,int>;
    std::priority_queue<Item,std::vector<Item>,std::greater<Item>> queue;
    auto offer = [&](int cell, int heading, double cost, int parent) {
        int id = cell*headings + heading;
        if (cost >= labels[id].cost) return;
        labels[id] = {cost,parent};
        // Euclidean lower bound plus one unavoidable layer change.
        double h = std::hypot(x[cell%nx]-x[gx], y[cell%area/nx]-y[gy]);
        if (cell/area!=goal/area) h += via;
        queue.emplace(cost+h,cost,id);
    };
    for (int s : sources) offer(s,free_heading,0,-1);
    int expanded = 0;
    while (!queue.empty()) {
        auto [estimate,cost,id] = queue.top();
        queue.pop();
        if (labels[id].cost != cost) continue;
        if (expanded>=budget) {
            std::cout << "budget " << expanded << '\n';
            return;
        }
        ++expanded;
        int cell=id/headings, heading=id%headings;
        if (cell==goal) {
            std::vector<int> chain;
            for (int p=id; p!=-1; p=labels[p].parent) chain.push_back(p/headings);
            std::cout.precision(17);
            std::cout << "found " << expanded << ' ' << cost;
            for (auto it=chain.rbegin(); it!=chain.rend(); ++it) std::cout << ' ' << *it;
            std::cout << '\n';
            return;
        }
        int i=cell%nx, j=cell%area/nx;
        for (int d=0; d<8; ++d) {
            if (!(edges[cell] & (1u<<d))) continue;
            int a=i+dx[d], b=j+dy[d];
            if (a<0 || b<0 || a>=nx || b>=ny) continue;
            if (heading!=free_heading && dx[d]*dx[heading]+dy[d]*dy[heading]<=0) continue;
            double u=x[a]-x[i], v=y[b]-y[j];
            if (dx[d] && dy[d] && std::abs(std::abs(u)-std::abs(v))>1e-10) continue;
            int next=cell+dx[d]+nx*dy[d];
            if (!edges[next]) continue;
            double penalty = (heading!=free_heading && heading!=d) ? bend : 0;
            offer(next,d,cost+std::hypot(u,v)+penalty,id);
        }
        if (via>0 && holes[cell%area]) {
            for (int k=0; k<layers; ++k) {
                int next = k*area+cell%area;
                if (next!=cell && edges[next]) offer(next,free_heading,cost+via,id);
            }
        }
    }
    std::cout << "blocked " << expanded << '\n';
}
} // namespace

int main() {
#ifdef _WIN32
    _setmode(_fileno(stdin), _O_BINARY);
#endif
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    std::cin.exceptions(std::ios::failbit | std::ios::badbit);
    try {
        search();
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 2;
    }
}
