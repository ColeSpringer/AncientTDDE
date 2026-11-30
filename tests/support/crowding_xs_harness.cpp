#include <array>
#include <cassert>
#include <iostream>
#include <string>
#include <vector>

using std::string;
using vector = std::array<float, 3>;

const int cAttributeGold = 3;
const int cUnitSizeX = 3;
const int cUnitSizeY = 4;
const int cClearanceSizeX = 200;
const int cClearanceSizeY = 201;

std::vector<std::vector<int>> ints;
std::vector<std::vector<float>> floats;
std::array<vector, 2> positions{};

int xsArrayCreateInt(int size, int value, const string&) {
    ints.emplace_back(size, value);
    return ints.size() - 1;
}
int xsArrayCreateFloat(int size, float value, const string&) {
    floats.emplace_back(size, value);
    return floats.size() - 1;
}
int xsArrayGetInt(int id, int index) { return ints.at(id).at(index); }
float xsArrayGetFloat(int id, int index) { return floats.at(id).at(index); }
void xsArraySetInt(int id, int index, int value) { ints.at(id).at(index) = value; }
void xsArraySetFloat(int id, int index, float value) { floats.at(id).at(index) = value; }
int xsArrayGetSize(int id) { return ints.at(id).size(); }

int xsGetPlayerUnitIds(int player, int unitClass, int id) {
    assert(player == 1 && unitClass == 919);
    if (id < 0) id = xsArrayCreateInt(0, -1, "traders");
    ints.at(id) = {0, 1};
    return id;
}

vector xsGetUnitPosition(int id) { return positions.at(id); }
float xsGetUnitAttribute(int id, int attribute) {
    if (attribute == cUnitSizeY && id == 1) return 0.25;
    if (attribute == cClearanceSizeX) return 0.30;
    if (attribute == cClearanceSizeY && id == 0) return 0.50;
    return 0.01;
}
float xsVectorGetX(vector position) { return position[0]; }
float xsVectorGetY(vector position) { return position[1]; }
vector xsVectorSet(float x, float y, float z) { return {x, y, z}; }
float xsPlayerAttribute(int, int) { return 0.0; }
int xsCreateUnit(int, int, vector, bool, bool, bool) { return -1; }
void xsChatData(const string& message) { std::cout << message << '\n'; }

// EMBEDDED_XS

int main() {
    ancientCrowdingStart(1, 1, 128, 919);
    for (int second = 1; second <= 90; ++second) {
        // The first trader stalls 23 seconds and moves before the first report.
        if (second > 24) positions[0][0] += 3.0;
        // The second stalls across two reports and moves throughout the third interval.
        if (second <= 10 || second > 60) positions[1][0] += 3.0;
        ancientCrowdingWatch();
    }
}
