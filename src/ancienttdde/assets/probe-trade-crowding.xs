// The trade crowding probe: a start pad names the running medium, More traders adds a batch of
// its traders, and every 30 seconds the chat reports how they fare.

// 0 until a start pad, then 1 for land or 2 for water, and 1 when the pad was a small one.
int crowdingMedium = 0;
int crowdingSmall = 0;
// The medium's trader, DE's class of its traders, and the pocket More traders fills.
int crowdingTrader = -1;
int crowdingClass = -1;
int crowdingX1 = 0;
int crowdingY1 = 0;
int crowdingX2 = 0;
int crowdingY2 = 0;
float crowdingGold = 0.0;
int crowdingSeconds = 0;
int crowdingStalls = 0;
int crowdingUnits = -1;
// Each trader's spot and how many samples it has kept within cCrowdingRadius tiles of it, as
// of the last sample, then as of this one.
int crowdingIds = -1;
int crowdingAnchorX = -1;
int crowdingAnchorY = -1;
int crowdingWithin = -1;
int crowdingSampled = 0;
int crowdingNextIds = -1;
int crowdingNextX = -1;
int crowdingNextY = -1;
int crowdingNextWithin = -1;
const int cCrowdingSlots = 400;
// A trader on its way leaves the radius within a few seconds. One that keeps within it for
// cCrowdingStalled samples is stalled.
const int cCrowdingRadius = 2;
const int cCrowdingStalled = 20;
const int cCrowdingReport = 30;

string ancientCrowdingDigit(int digit = 0) {
    if (digit == 1) return ("1");
    if (digit == 2) return ("2");
    if (digit == 3) return ("3");
    if (digit == 4) return ("4");
    if (digit == 5) return ("5");
    if (digit == 6) return ("6");
    if (digit == 7) return ("7");
    if (digit == 8) return ("8");
    if (digit == 9) return ("9");
    return ("0");
}

// Chat lines join text only, so numbers are written out digit by digit.
string ancientCrowdingText(int value = 0) {
    int rest = value;
    if (rest < 0) rest = 0 - rest;
    string text = ancientCrowdingDigit(rest % 10);
    rest = rest / 10;
    while (rest > 0) {
        text = ancientCrowdingDigit(rest % 10) + text;
        rest = rest / 10;
    }
    if (value < 0) text = "-" + text;
    return (text);
}

// The whole part of a non-negative value, built bit by bit to stay an integer.
int ancientCrowdingWhole(float value = 0.0) {
    int whole = 0;
    int step = 1048576;
    while (step > 0) {
        if (whole + step <= value) whole = whole + step;
        step = step / 2;
    }
    return (whole);
}

// A size in tiles, to two decimals.
string ancientCrowdingSize(float tiles = 0.0) {
    int hundredths = ancientCrowdingWhole(100.0 * tiles + 0.5);
    string decimals = ancientCrowdingDigit((hundredths / 10) % 10) + ancientCrowdingDigit(hundredths % 10);
    return (ancientCrowdingText(hundredths / 100) + "." + decimals);
}

string ancientCrowdingRange(int attribute = 0, int traders = 0) {
    if (traders <= 0) return ("none");
    float smallest = xsGetUnitAttribute(xsArrayGetInt(crowdingUnits, 0), attribute);
    float largest = smallest;
    for (index = 1; < traders) {
        float value = xsGetUnitAttribute(xsArrayGetInt(crowdingUnits, index), attribute);
        if (value < smallest) smallest = value;
        if (value > largest) largest = value;
    }
    if (smallest < 0.0) return ("unavailable");
    string low = ancientCrowdingSize(smallest);
    string high = ancientCrowdingSize(largest);
    if (low == high) return (low);
    return (low + "-" + high);
}

string ancientCrowdingGold(float gold = 0.0) {
    if (gold < 0.0) return ("-" + ancientCrowdingText(ancientCrowdingWhole(0.0 - gold)));
    return ("+" + ancientCrowdingText(ancientCrowdingWhole(gold)));
}

string ancientCrowdingRun() {
    string medium = "land";
    if (crowdingMedium == 2) medium = "water";
    if (crowdingSmall == 1) return (medium + " small");
    return (medium + " stock");
}

// A start pad's run: its medium and size, its trader and class, the pocket More traders fills,
// and the gold it starts from.
void ancientCrowdingStart(int medium = 0, int small = 0, int trader = -1, int traderClass = -1,
    int x1 = 0, int y1 = 0, int x2 = 0, int y2 = 0)
{
    crowdingMedium = medium;
    crowdingSmall = small;
    crowdingTrader = trader;
    crowdingClass = traderClass;
    crowdingX1 = x1;
    crowdingY1 = y1;
    crowdingX2 = x2;
    crowdingY2 = y2;
    crowdingGold = xsPlayerAttribute(1, cAttributeGold);
    crowdingSeconds = 0;
    crowdingStalls = 0;
    crowdingSampled = 0;
    xsChatData("Crowding run " + ancientCrowdingRun() + " started. The chat reports every 30 seconds.");
}

// Add up to count traders of the running medium on free tiles of its pocket. A native trigger
// sends them to trade a second or more later.
void ancientCrowdingMore(int count = 10) {
    if (crowdingMedium == 0) return;
    int made = 0;
    for (y = crowdingY1; <= crowdingY2) {
        for (x = crowdingX1; <= crowdingX2) {
            if (made < count) {
                vector spot = xsVectorSet(1.0 * x + 0.5, 1.0 * y + 0.5, 0.0);
                if (xsCreateUnit(crowdingTrader, 1, spot, false, true, true) >= 0) made = made + 1;
            }
        }
    }
    xsChatData("More traders: " + ancientCrowdingText(made) + " added.");
}

// Where this trader was in the last sample, or -1. A list that has not changed keeps each
// trader at its place, so that place is tried first.
int ancientCrowdingSlot(int unit = -1, int guess = 0) {
    if ((guess < crowdingSampled) && (xsArrayGetInt(crowdingIds, guess) == unit)) return (guess);
    for (slot = 0; < crowdingSampled) {
        if (xsArrayGetInt(crowdingIds, slot) == unit) return (slot);
    }
    return (-1);
}

// Follow the running medium's traders, loaded carts included, as the runtime follows Kings on
// the shop's pads, and report every cCrowdingReport samples.
void ancientCrowdingSample() {
    if (crowdingIds < 0) {
        crowdingIds = xsArrayCreateInt(cCrowdingSlots, -1, "crowdingIds");
        crowdingAnchorX = xsArrayCreateFloat(cCrowdingSlots, 0.0, "crowdingAnchorX");
        crowdingAnchorY = xsArrayCreateFloat(cCrowdingSlots, 0.0, "crowdingAnchorY");
        crowdingWithin = xsArrayCreateInt(cCrowdingSlots, 0, "crowdingWithin");
        crowdingNextIds = xsArrayCreateInt(cCrowdingSlots, -1, "crowdingNextIds");
        crowdingNextX = xsArrayCreateFloat(cCrowdingSlots, 0.0, "crowdingNextX");
        crowdingNextY = xsArrayCreateFloat(cCrowdingSlots, 0.0, "crowdingNextY");
        crowdingNextWithin = xsArrayCreateInt(cCrowdingSlots, 0, "crowdingNextWithin");
    }
    crowdingUnits = xsGetPlayerUnitIds(1, crowdingClass, crowdingUnits);
    int traders = xsArrayGetSize(crowdingUnits);
    if (traders > cCrowdingSlots) traders = cCrowdingSlots;
    bool newInterval = (crowdingSeconds % cCrowdingReport) == 0;
    float reach = 1.0 * (cCrowdingRadius * cCrowdingRadius);
    for (index = 0; < traders) {
        int unit = xsArrayGetInt(crowdingUnits, index);
        vector position = xsGetUnitPosition(unit);
        float anchorX = xsVectorGetX(position);
        float anchorY = xsVectorGetY(position);
        int within = 0;
        int slot = ancientCrowdingSlot(unit, index);
        if (slot >= 0) {
            float dx = anchorX - xsArrayGetFloat(crowdingAnchorX, slot);
            float dy = anchorY - xsArrayGetFloat(crowdingAnchorY, slot);
            if (dx * dx + dy * dy <= reach) {
                anchorX = xsArrayGetFloat(crowdingAnchorX, slot);
                anchorY = xsArrayGetFloat(crowdingAnchorY, slot);
                within = xsArrayGetInt(crowdingWithin, slot) + 1;
            }
        }
        // Count a stall once when it qualifies, then once in each interval it continues into.
        if ((within == cCrowdingStalled) || (newInterval && (within > cCrowdingStalled))) {
            crowdingStalls = crowdingStalls + 1;
        }
        xsArraySetInt(crowdingNextIds, index, unit);
        xsArraySetFloat(crowdingNextX, index, anchorX);
        xsArraySetFloat(crowdingNextY, index, anchorY);
        xsArraySetInt(crowdingNextWithin, index, within);
    }
    // This sample replaces the last only after every trader has been compared with it.
    for (record = 0; < traders) {
        xsArraySetInt(crowdingIds, record, xsArrayGetInt(crowdingNextIds, record));
        xsArraySetFloat(crowdingAnchorX, record, xsArrayGetFloat(crowdingNextX, record));
        xsArraySetFloat(crowdingAnchorY, record, xsArrayGetFloat(crowdingNextY, record));
        xsArraySetInt(crowdingWithin, record, xsArrayGetInt(crowdingNextWithin, record));
    }
    crowdingSampled = traders;
    crowdingSeconds = crowdingSeconds + 1;
    if ((crowdingSeconds % cCrowdingReport) != 0) return;
    float gained = xsPlayerAttribute(1, cAttributeGold) - crowdingGold;
    xsChatData("Crowding " + ancientCrowdingRun() + " at " + ancientCrowdingText(crowdingSeconds) + " s: "
        + ancientCrowdingGold(gained) + " gold, " + ancientCrowdingText(traders) + " traders, "
        + ancientCrowdingText(crowdingStalls) + " stalls of " + ancientCrowdingText(cCrowdingStalled)
        + " s or more seen in this interval. Size X " + ancientCrowdingRange(cUnitSizeX, traders)
        + ", Y " + ancientCrowdingRange(cUnitSizeY, traders)
        + ". Clearance X " + ancientCrowdingRange(cClearanceSizeX, traders)
        + ", Y " + ancientCrowdingRange(cClearanceSizeY, traders) + ".");
    crowdingStalls = 0;
}

rule ancientCrowdingWatch
active
minInterval 1
{
    if (crowdingMedium > 0) ancientCrowdingSample();
}
