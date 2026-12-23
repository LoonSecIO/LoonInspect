// Whether this build offers standing orders (#1169). The server withholds their switch
// (`WITHHELD_FLAGS` in `backend/app/core/feature_flags.py`) until a release offers them. Until then
// the Ask page draws nothing of them and asks the server for none.
// `backend/tests/agent/test_agent_order_page_words.py` holds this to the server's registry, so the
// two change together.
export const STANDING_ORDERS_OFFERED: boolean = false;
