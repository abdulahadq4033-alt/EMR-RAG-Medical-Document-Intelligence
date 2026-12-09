# Authentication and Authorization

Authenticate the principal using a vetted session/token approach. Resolve tenant membership and permissions server-side. Enforce resource-level policy for every patient/document endpoint. Use deny-by-default and conceal resource existence where appropriate. Establish RLS tenant context transaction-locally after authorization. Test unauthenticated, wrong-tenant, wrong-patient and insufficient-role cases.
