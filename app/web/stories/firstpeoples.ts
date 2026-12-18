// First peoples of North America: the story from the mock-up, in eight chapters. Most chapters are
// typed in (dates and notes with links) or drawn from the typed-in First peoples list (contract
// first_peoples.yaml); the land and today's figures come from the loaded data.

import type { Story } from "@/lib/story";

const W = (t: string) => `https://en.wikipedia.org/wiki/${t}`;

export const FIRST_PEOPLES_STORY: Story = {
  id: "first-peoples", group: "power", title: "First peoples of North America", colour: "#b5651d",
  blurb: "Millions of people in hundreds of nations, then epidemics, wars, treaties and removal. How the land was handed over, and where Native Americans live today.",
  sources: "Typed-in nations, events and population estimates (Wikipedia and the scholars named); US Forest Service map of Royce's land cessions; "
    + "US Census Bureau (counts, American Community Survey); Statistics Canada, Stats NZ and the ABS (shares).",
  steps: [
    { kind: "timeline", kicker: "Before 1492", phase: "observed",
      say: "North America was not empty. Farmers along the Mississippi built Cahokia, a town of perhaps 15,000 people round earth pyramids; Pueblo peoples built stone towns in the south-west; the Haudenosaunee joined five nations in a league with its own constitution.",
      items: [
        { year: 900, label: "Maize farming spreads up the Mississippi", url: W("Mississippian_culture") },
        { year: 1050, label: "Cahokia grows into a city", note: "Monks Mound is the largest earthwork north of Mexico.", url: W("Cahokia") },
        { year: 1100, label: "Chaco Canyon's great houses at their height", url: W("Chaco_Culture_National_Historical_Park") },
        { year: 1350, label: "Cahokia emptied", note: "Probably drought, floods and fighting together.", url: W("Cahokia") },
        { year: 1450, label: "Haudenosaunee (Iroquois) League", note: "Date argued over: 1142 to about 1450.", url: W("Iroquois_Confederacy") },
      ] },
    { kind: "view", view: "firstpeoples", part: "nations", kicker: "Nations through time", phase: "observed",
      say: "Twenty of the hundreds of nations, each at the years it was a power on its own land. Horses from Spain remade the plains: the Comanche and Lakota became great horse powers only in the 1700s." },
    { kind: "view", view: "firstpeoples", part: "population", kicker: "Disease and decline", phase: "observed",
      say: "Nobody counted before 1492, so estimates range from about 2 to 18 million people north of Mexico. Smallpox, measles and flu, new to the Americas, killed most of them, often before any settler arrived. By 1900 the US census counted fewer than 240,000. The number has grown ever since." },
    { kind: "timeline", kicker: "Wars, massacres and treaties", phase: "observed",
      say: "Three centuries of fighting and treaty-making, as settlers pushed west. Treaties promised land 'as long as the grass grows'; many were broken within years.",
      items: [
        { year: 1616, label: "Epidemic empties New England's coast", url: W("1616_New_England_infection") },
        { year: 1637, label: "Mystic massacre (Pequot War)", url: W("Mystic_massacre") },
        { year: 1675, label: "King Philip's War", url: W("King_Philip%27s_War") },
        { year: 1680, label: "Pueblo Revolt drives out the Spanish for 12 years", url: W("Pueblo_Revolt") },
        { year: 1795, label: "Treaty of Greenville", note: "Most of Ohio handed over.", url: W("Treaty_of_Greenville") },
        { year: 1811, label: "Battle of Tippecanoe", note: "Tecumseh's alliance broken.", url: W("Battle_of_Tippecanoe") },
        { year: 1864, label: "Sand Creek massacre", url: W("Sand_Creek_massacre") },
        { year: 1868, label: "Fort Laramie treaty: the Great Sioux Reservation", url: W("Treaty_of_Fort_Laramie_(1868)") },
        { year: 1876, label: "Little Bighorn", url: W("Battle_of_the_Little_Bighorn") },
        { year: 1890, label: "Wounded Knee massacre", url: W("Wounded_Knee_massacre") },
      ] },
    { kind: "view", view: "firstpeoples", part: "land", kicker: "Land handed over", phase: "observed",
      say: "Royce's map of 1899 shows every piece of land ceded to the United States by treaty or law. Most went between 1800 and 1870." },
    { kind: "timeline", kicker: "Removal and reservations", phase: "observed",
      say: "The Indian Removal Act of 1830 forced the south-eastern nations west of the Mississippi; thousands of Cherokee died on the way. Later laws broke reservations into private plots and sold the 'surplus': Native land fell from about 560,000 km² in 1887 to about 190,000 km² by 1934.",
      items: [
        { year: 1830, label: "Indian Removal Act", url: W("Indian_Removal_Act") },
        { year: 1838, label: "Trail of Tears (Cherokee removal)", note: "About 4,000 of some 16,000 died.", url: W("Trail_of_Tears") },
        { year: 1864, label: "Long Walk of the Navajo", url: W("Long_Walk_of_the_Navajo") },
        { year: 1871, label: "Canada's numbered treaties begin", url: W("Numbered_Treaties") },
        { year: 1887, label: "Dawes Act breaks up reservations", url: W("Dawes_Act") },
        { year: 1924, label: "US citizenship for all Native Americans", url: W("Indian_Citizenship_Act") },
        { year: 1934, label: "Indian Reorganization Act ends allotment", url: W("Indian_Reorganization_Act") },
        { year: 1999, label: "Nunavut, an Inuit-run territory", url: W("Nunavut") },
      ] },
    { kind: "states", indicator: "usreg_native_share", show: "map", label: "Share of people who are American Indian or Alaska Native (alone)", kicker: "Where they live today",
      say: (d) => { const t = d.rows.slice(0, 3); return t.length ? `Highest shares in ${d.year}: ${t.map((r) => `${r.name} ${d.fmt(r.value)}`).join(", ")}. Click Reservations and reserves on the map for each reservation.` : "The US state figures are not loaded yet: they come with the American Community Survey (needs the Census key) after a refresh."; } },
    { kind: "view", view: "firstpeoples", part: "shares", kicker: "Compared with Māori and Aboriginal Australians", phase: "observed",
      say: "About one in six New Zealanders is Māori, a far bigger share than in the other three countries, where settlers came in larger numbers and Indigenous peoples were pushed further aside. Treaties mattered in all four, but only New Zealand's became a founding document." },
  ],
};
