# Privacy

This covers the hosted environment-data MCP server that AI assistants connect to ([how](mcp/README.md)). The skills' scripts run on your own machine and send nothing to us.

**What the server receives.** The points you ask about (an id, latitude, longitude and, for some requests, a date per point) and what you ask for (variables, period, summary). It asks for nothing else: no account, no name, no cookies. It does not know whether a point is your location or anyone's.

**What it keeps.**

- Nothing from a normal request. It reads the data for your points, answers, and forgets them.
- A table too large for a chat message is saved for up to 30 minutes so you can download it, then deleted. It holds the ids, dates and values, not the coordinates. Anyone with its link can read it in that time; the link is random and cannot be guessed.
- When a request fails, the error message, which can name point ids, is kept in the server's logs for up to 30 days to fix problems.
- We do not keep your IP address. Google's network sees it to deliver the request, as for any website.

**Where it runs.** On Google Cloud Run in the United States (us-west1). Google handles the traffic under its own terms. The server reads public data stores (Amazon S3, Hugging Face, ECMWF); those requests come from the server, not from you.

**What we do with it.** Nothing else. It is not shared, sold or used to train models.

**What you can do.** Use plain ids such as 1, 2, 3 instead of names, and displaced coordinates where locations are sensitive, as tricot sites are. Or run the skills' scripts yourself, so your points never leave your machine.

**Questions.** Open an issue at https://github.com/AgrDataSci/environment-data/issues.

Last updated 8 December 2026.
