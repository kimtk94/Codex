# Base R oracle; independently use reduced/full least squares on CLR.
x <- read.csv("microbiome_fixtures.csv",stringsAsFactors=FALSE)
out <- list()
for(id in unique(x$case)){
 d <- x[x$case==id,]
 counts <- as.matrix(d[,c("x","y","z","absent")])
 counts <- counts[,colSums(counts)>0,drop=FALSE]
 p <- t(apply(counts,1,function(v) {
   z <- v==0
   ifelse(z,d$delta[1],v/sum(v)*(1-sum(z)*d$delta[1]))
 }))
 l <- log(p); y <- l-rowMeans(l)
 blocks <- split(seq_len(nrow(d)),d$stratum)
 base <- if(length(blocks)==1) matrix(1,nrow(d),1) else model.matrix(~factor(d$stratum)-1)
 reduced <- sum(lm.fit(base,y)$residuals^2)
 obs <- lapply(blocks,function(b) b[d$treated[b]==1])
 al <- lapply(seq_along(blocks),function(j) combn(blocks[[j]],length(obs[[j]]),simplify=FALSE))
 grid <- expand.grid(lapply(al,seq_along))
 score <- function(a){
  tr <- as.integer(seq_len(nrow(d))%in%unlist(a))
  max(0,min(1,1-sum(lm.fit(cbind(base,tr),y)$residuals^2)/reduced))
 }
 dispersion <- function(a){
  i <- unlist(a); j <- setdiff(seq_len(nrow(d)),i)
  md <- function(k) mean(sqrt(rowSums(sweep(y[k,,drop=FALSE],2,colMeans(y[k,,drop=FALSE]))^2)))
  md(i)-md(j)
 }
 o <- score(obs); enabled <- d$design[1]=="independent"
 od <- if(enabled) dispersion(obs) else NA_real_
 extreme <- de <- 0
 for(k in seq_len(nrow(grid))){
   a <- lapply(seq_along(al),function(j) al[[j]][[grid[k,j]]])
   extreme <- extreme+as.integer(score(a)>=o-1e-12)
   if(enabled) de <- de+as.integer(abs(dispersion(a))>=abs(od)-1e-12*sqrt(reduced))
 }
 out[[id]] <- data.frame(case=id,design=d$design[1],delta=d$delta[1],allocations=nrow(grid),r2=o,extreme=extreme,p=extreme/nrow(grid),disp=od,disp_extreme=if(enabled) de else NA,disp_p=if(enabled) de/nrow(grid) else NA)
}
options(digits=17)
write.table(do.call(rbind,out),"microbiome_r.csv",sep=",",row.names=FALSE,quote=FALSE,na="",eol="\n")
cat("R_CASES=",length(out),"\n",sep="")
