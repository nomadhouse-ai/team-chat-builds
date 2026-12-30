// The public keys of our bots, as hex and without names. Only a card signed by one of them runs.
// An empty list turns every card into its picture: this is the switch of the whole feature.
// The field keeps its name in the built pages: `mac.py check-app` finds the list there and compares it with this one.
export default { nomadCardBots: [] };
