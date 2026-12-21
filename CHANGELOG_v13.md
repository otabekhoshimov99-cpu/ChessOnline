# ChessOnline 13-point update — based on v6.8

- Preserved the full v6.8 app and its existing screens, profile, rating, history, chess assets, bot and server routes.
- Increased the visual scale of important text and touch controls; added a presentation-only CSS layer and cache-busting asset versions.
- Reduced board themes to Royal, Emerald and Rose; added three persisted piece-color palettes.
- Added ten reactions and a longer reaction animation.
- Added waiting-room cancel-invite flow; cancelled invite IDs are rejected by the server.
- Added active-game discovery on app reopen and paused online clocks while a player is disconnected; resume after all participants reconnect.
- Fixed a null access to the absent legacy `pieceSkins` element that could stop the remainder of front-end initialization.
- Added the user's supplied ChessOnline image to invite cards sent via Telegram `sendPhoto`, with the exact room's Mini App URL on the accept button.
- Added static verification scripts for existing behavior and the 13-point changes.

Live Telegram delivery, two-account games, Telegram WebView layout and Railway persistence still require end-to-end testing in the deployed environment.
