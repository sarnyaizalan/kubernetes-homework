Fault tolerance and application recovery

What is the role of a Deployment?
A Deployment describes the desired state of an application: which image to run,
how many replicas, and how to update them. It manages ReplicaSets, and on an
image change it performs a rolling update by creating a new ReplicaSet and
scaling the old one down step by step.

What is the role of a ReplicaSet?
A ReplicaSet keeps the given number of Pods with matching labels running. If
there are fewer Pods than desired, it creates new ones; if there are more, it
deletes the extra ones.

What is the role of a Service?
A Service gives a stable name (DNS) and virtual IP to a changing set of Pods
selected by labels, and load balances requests between them. Clients such as
Nginx and the load generator do not need to know the Pod IP addresses.

Why does deleting a Pod not permanently break the application?
The ReplicaSet notices that the number of running Pods is lower than desired and
immediately creates a replacement Pod. Meanwhile the Service sends traffic only
to the remaining ready Pods, and adds the new Pod once its readiness probe
succeeds.

What happens to the HPA replica count when a Python Pod is deleted?
Nothing. The HPA sets the desired replica count of the Deployment; deleting a Pod
does not change it. The ReplicaSet creates a replacement Pod so the actual count
returns to the same desired number.
