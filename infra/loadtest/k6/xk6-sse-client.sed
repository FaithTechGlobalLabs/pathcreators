# xk6-sse v0.2.0, sse.go (applied by run.sh to the sum-checked module source): pass the
# *Client to the setup function, not a **Client (whose methods the JS runtime can't see, so
# `client.on` is undefined under k6 v2).
s/rt\.ToValue(&client))/rt.ToValue(client))/
