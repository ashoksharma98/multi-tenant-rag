# Tidewater Tracking API: Developer Guide

Requests are authenticated with an API key sent in the X-Tidewater-Key header. Keys are created in the customer portal and expire after 365 days. Each account can hold up to five active keys, so that they can be replaced without downtime.

The API allows 120 requests per minute for each key. When the limit is exceeded, the server answers with status 429 and a Retry-After header. Batch lookups of up to 50 tracking numbers count as a single request.

A shipment moves through the states booked, collected, in_transit, out_for_delivery and delivered. The state exception is used when a delivery fails, or when customs holds the goods.

Webhooks are sent when a shipment changes state. Each webhook is signed with HMAC-SHA256, and the receiver should compare the signature before trusting the content. Failed webhooks are retried eight times over 24 hours, with growing pauses.

List endpoints return 100 items at a time with a cursor for the next page. Cursors stay valid for 15 minutes. Tracking history is available for 18 months after delivery, and is then deleted.

The sandbox at sandbox.tidewater.example accepts any key that starts with test_. Sandbox shipments advance by one state every minute and never cause a real collection.

Version 1 of the API will be switched off on 30 June 2027. Version 2 replaces numeric status codes with the state names listed above.
