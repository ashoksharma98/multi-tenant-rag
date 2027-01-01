# Tidewater Tracking API, version 1 (legacy)

This guide describes the old version of the API. New customers should use version 2.

Requests are authenticated with a user name and password sent as basic authentication. Accounts are limited to one set of credentials, which never expires.

The API allows 30 requests per minute for each account. When the limit is exceeded, the connection is closed without a response. Batch lookups are not available.

A shipment is described by a numeric status code: 10 for booked, 20 for collected, 30 for in transit, 40 for out for delivery, 50 for delivered and 90 for a problem.

There are no webhooks. Clients have to poll for changes, and should wait at least five minutes between two requests for the same shipment.

List endpoints return 25 items on numbered pages. Tracking history is available for six months after delivery.
