// New accounts finish setting up first. Kept for this tab only, so it survives the trip to Google and back.
const KEY = "jarvis_next_welcome";
export const settingUp = () => sessionStorage.getItem(KEY) !== null;
export const startSetup = () => sessionStorage.setItem(KEY, "1");
export const finishSetup = () => sessionStorage.removeItem(KEY);
