// Keeps the console window title on "worldmodel web" (or WORLDMODEL_WINDOW_TITLE).
// Next.js renames its process "next-server (vX)", and on Windows that also renames
// the console window, so it was hard to tell which window belonged to which app.
// Loaded through NODE_OPTIONS=--require by start.bat; harmless anywhere else.
const name = process.env.WORLDMODEL_WINDOW_TITLE || "worldmodel web";
try {
  process.title = name;
  Object.defineProperty(process, "title", {
    configurable: true,
    enumerable: true,
    get: () => name,
    set: () => {},
  });
} catch {
  // A Node without a settable title: leave it as it is.
}
