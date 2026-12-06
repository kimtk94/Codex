# Independent R oracle: direct enumeration and base-R p.adjust.
x <- read.csv("fixtures.csv", stringsAsFactors=FALSE)
reg <- list(R1=c(G1=1,G2=-1,G3=1), R2=c(G2=1,G4=-1), R3=c(G1=-1,G3=1,G5=-1))
out <- list()
for(id in unique(x$case)) {
 d <- x[x$case==id,]
 blocks <- split(seq_len(nrow(d)),d$stratum)
 obs <- lapply(blocks,function(i) i[d$treated[i]==1])
 al <- lapply(seq_along(blocks),function(j) combn(blocks[[j]],length(obs[[j]]),simplify=FALSE))
 grid <- expand.grid(lapply(al,seq_along))
 # Subtract gene-specific baseline before computing scores. Input is binary-exact.
 e <- as.matrix(d[,paste0("G",1:5)])
 e <- sweep(e,2,e[1,],"-")
 ans <- list()
 for(nm in names(reg)) {
  t <- reg[[nm]]
  z <- as.vector(e[,names(t),drop=FALSE]%*%t)*4
  # 60 is divisible by every group size in the fixture designs.
  stat <- function(a) sum(vapply(seq_along(blocks),function(j) {
   b <- blocks[[j]]; u <- a[[j]]; v <- setdiff(b,u)
   sum(z[u])*60/length(u)-sum(z[v])*60/length(v)
  },numeric(1)))
  observed <- stat(obs)
  null <- apply(grid,1,function(row) stat(lapply(seq_along(al),function(j) al[[j]][[row[j]]])))
  k <- sum(abs(null)>=abs(observed))
  ans[[nm]] <- data.frame(case=id,design=d$design[1],allocations=nrow(grid),regulator=nm,effect=observed/(4*60*length(blocks)*length(t)),extreme=k,p=k/nrow(grid))
 }
 a <- do.call(rbind,ans); a$bh <- p.adjust(a$p,"BH"); a$by <- p.adjust(a$p,"BY"); out[[id]] <- a
}
options(digits=17)
write.table(do.call(rbind,out),"r.csv",sep=",",row.names=FALSE,col.names=TRUE,quote=FALSE,eol="\n")
cat("R_ROWS=",nrow(do.call(rbind,out)),"\n",sep="")
