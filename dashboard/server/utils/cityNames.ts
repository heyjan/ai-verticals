const CITY_ALIASES: Record<string, string> = {
  'dusseldorf': 'düsseldorf',
  'frankfurt am main': 'frankfurt',
  'freiburg im breisgau': 'freiburg',
  'gottingen': 'göttingen',
  'hanover': 'hannover',
  'cologne': 'köln',
  'koln': 'köln',
  'lubeck': 'lübeck',
  'munich': 'münchen',
  'munchen': 'münchen',
  'munster': 'münster',
  'nuremberg': 'nürnberg',
  'nurnberg': 'nürnberg',
  'saarbrucken': 'saarbrücken',
  'tubingen': 'tübingen',
  'wurzburg': 'würzburg',
  'metropolregion münchen': 'münchen',
  'metropolregion berlin/brandenburg': 'berlin',
  'metropolregion berlin': 'berlin',
  'region stuttgart': 'stuttgart',
  'region hannover': 'hannover',
  'großraum münchen': 'münchen',
  'großraum berlin': 'berlin',
  'großraum stuttgart': 'stuttgart',
  'raum münchen': 'münchen',
  'raum stuttgart': 'stuttgart',
  'raum frankfurt': 'frankfurt',
  'raum köln': 'köln',
  'metropolregion hannover-braunschweig-göttingen-wolfsburg': 'hannover',
  'metropole ruhr': 'essen',
}

export function canonicalCity(city: string) {
  const key = city.trim().toLowerCase()
  return Object.hasOwn(CITY_ALIASES, key) ? CITY_ALIASES[key] ?? key : key
}

export function cityNames(city: string) {
  const key = canonicalCity(city)
  return [key, ...Object.keys(CITY_ALIASES).filter(name => CITY_ALIASES[name] === key)]
}
